import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

/// 反應核心的前向計算（純 Dart，不需要推論套件）。
///
/// 權重由 model/export.py 從 PyTorch 匯出：reaction_core.json 記形狀與欄位順序，
/// reaction_core.bin 是 float32（little-endian）。結構和 model/petmodel/net.py 相同：
///   e = ReLU(W_e x + b_e)；h = GRU(e, h)；logits = W_π h + b_π；fear = sigmoid(w_s h + b_s)
/// 每 0.1 秒算一次，約 7.8 萬次乘加。
class ReactionCore {
  ReactionCore._(this.features, this.intents, this.dt, this.nIn, this.nE, this.nH, Float32List w, Map<String, dynamic> t)
      : _wIn = _slice(w, t['inp.0.weight']),
        _bIn = _slice(w, t['inp.0.bias']),
        _wIh = _slice(w, t['gru.weight_ih_l0']),
        _wHh = _slice(w, t['gru.weight_hh_l0']),
        _bIh = _slice(w, t['gru.bias_ih_l0']),
        _bHh = _slice(w, t['gru.bias_hh_l0']),
        _wA = _slice(w, t['intent.weight']),
        _bA = _slice(w, t['intent.bias']),
        _wF = _slice(w, t['fear.weight']),
        _bF = _slice(w, t['fear.bias']),
        h = Float32List(nH),
        logits = Float64List(intents.length),
        _e = Float32List(nE),
        _gi = Float32List(3 * nH),
        _gh = Float32List(3 * nH);

  /// 這個 App 版本的特徵順序（必須和 model/petmodel/schema.py 的 FEATURES 一樣，載入時會檢查）
  static const List<String> expectedFeatures = [
    'touch_head', 'touch_cheek', 'touch_back', 'touch_belly', 'touch_tail', 'touch_legs',
    'touch_stroking', 'touch_speed', 'touch_poke',
    'mic_on', 'sound_level', 'sound_loud_onset', 'voice_now',
    'cam_on', 'cam_motion', 'cam_motion_burst',
    'need_fatigue', 'need_boredom', 'need_loneliness',
    'trait_activity', 'trait_sociability', 'trait_fearfulness', 'trait_impulsiveness',
    'prev_rest', 'prev_sleep', 'prev_explore', 'prev_groom', 'prev_watch',
    'prev_avoid', 'prev_approach', 'prev_enjoy_pet', 'prev_annoyed', 'prev_refuse',
  ];
  static const List<String> expectedIntents = [
    'rest', 'sleep', 'explore', 'groom', 'watch', 'avoid', 'approach', 'enjoy_pet', 'annoyed', 'refuse',
  ];

  final List<String> features, intents;
  final double dt;

  /// 抽意圖時建議的溫度（model/export.py 寫進 manifest；evaluate.py 用同一個值量行為）
  double temperature = 1;
  final int nIn, nE, nH;
  final Float32List _wIn, _bIn, _wIh, _wHh, _bIh, _bHh, _wA, _bA, _wF, _bF;

  /// 短期狀態（記得剛剛發生的事）
  final Float32List h;

  /// 最近一次的輸出
  final Float64List logits;
  double fear = 0;

  final Float32List _e, _gi, _gh;

  static Float32List _slice(Float32List w, dynamic spec) {
    final m = spec as Map<String, dynamic>;
    final shape = (m['shape'] as List).cast<num>();
    final n = shape.fold<int>(1, (a, b) => a * b.toInt());
    final off = (m['offset'] as num).toInt();
    return Float32List.sublistView(w, off, off + n);
  }

  /// [manifestJson]：reaction_core.json 的內容；[bin]：reaction_core.bin 的位元組
  factory ReactionCore.fromBytes(String manifestJson, ByteData bin) {
    final m = jsonDecode(manifestJson) as Map<String, dynamic>;
    if (m['format'] != 'pet-reaction-core') throw const FormatException('not a reaction core');
    final feats = (m['features'] as List).cast<String>();
    final ints = (m['intents'] as List).cast<String>();
    if (feats.join(',') != expectedFeatures.join(',')) {
      throw FormatException('feature order mismatch: ${feats.length} vs ${expectedFeatures.length}');
    }
    if (ints.join(',') != expectedIntents.join(',')) throw const FormatException('intent list mismatch');
    final count = (m['count'] as num).toInt();
    if (bin.lengthInBytes != count * 4) throw FormatException('weights: ${bin.lengthInBytes} bytes, want ${count * 4}');
    final w = Float32List(count);
    for (var i = 0; i < count; i++) {
      w[i] = bin.getFloat32(i * 4, Endian.little);
    }
    return ReactionCore._(feats, ints, (m['dt'] as num).toDouble(), feats.length, (m['embed'] as num).toInt(),
        (m['hidden'] as num).toInt(), w, m['tensors'] as Map<String, dynamic>)
      ..temperature = (m['temperature'] as num?)?.toDouble() ?? 1;
  }

  int get paramCount => _wIn.length + _bIn.length + _wIh.length + _wHh.length + _bIh.length + _bHh.length +
      _wA.length + _bA.length + _wF.length + _bF.length;

  void reset() => h.fillRange(0, h.length, 0);

  static double _sig(double v) => 1 / (1 + math.exp(-v));

  /// 吃一步的特徵 x（長度 = features.length），更新 h、logits、fear
  void step(List<double> x) {
    assert(x.length == nIn);
    for (var i = 0; i < nE; i++) {
      var s = _bIn[i].toDouble();
      final row = i * nIn;
      for (var j = 0; j < nIn; j++) {
        s += _wIn[row + j] * x[j];
      }
      _e[i] = s > 0 ? s : 0;
    }
    for (var i = 0; i < 3 * nH; i++) {
      var a = _bIh[i].toDouble();
      final ri = i * nE;
      for (var j = 0; j < nE; j++) {
        a += _wIh[ri + j] * _e[j];
      }
      _gi[i] = a;
      var b = _bHh[i].toDouble();
      final rh = i * nH;
      for (var j = 0; j < nH; j++) {
        b += _wHh[rh + j] * h[j];
      }
      _gh[i] = b;
    }
    // PyTorch GRU 的閘門順序：r（reset）、z（update）、n（new）
    for (var k = 0; k < nH; k++) {
      final r = _sig(_gi[k] + _gh[k]);
      final z = _sig(_gi[nH + k] + _gh[nH + k]);
      final n = _tanh(_gi[2 * nH + k] + r * _gh[2 * nH + k]);
      h[k] = (1 - z) * n + z * h[k];
    }
    for (var i = 0; i < logits.length; i++) {
      var s = _bA[i].toDouble();
      final row = i * nH;
      for (var j = 0; j < nH; j++) {
        s += _wA[row + j] * h[j];
      }
      logits[i] = s;
    }
    var f = _bF[0].toDouble();
    for (var j = 0; j < nH; j++) {
      f += _wF[j] * h[j];
    }
    fear = _sig(f);
  }

  static double _tanh(double v) {
    if (v > 20) return 1;
    if (v < -20) return -1;
    final e = math.exp(2 * v);
    return (e - 1) / (e + 1);
  }

  /// 各意圖的機率（softmax，溫度 [temperature]）
  List<double> probs({double temperature = 1}) {
    var mx = -double.infinity;
    for (final v in logits) {
      if (v > mx) mx = v;
    }
    final p = [for (final v in logits) math.exp((v - mx) / temperature)];
    final sum = p.fold<double>(0, (a, b) => a + b);
    return [for (final v in p) v / sum];
  }
}
