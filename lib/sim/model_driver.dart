import 'dart:math' as math;

import 'needs.dart';
import 'profile.dart';
import 'reaction_core.dart';
import 'stimuli.dart';
import 'util.dart';

/// 把每一幀的感測整理成「每 0.1 秒一步」的特徵，交給反應核心，再抽出這一步的意圖。
///
/// 特徵的順序和意思必須和 model/petmodel/data.py 的 features() 一樣（ReactionCore 載入時檢查欄位名稱）。
/// 0.1 秒內的合併規則：有沒有發生（戳、突然大聲、說話、大動作）取「任一幀有」，
/// 音量和動作量取最大值，觸控部位和速度取最後一次摸到的那一幀。
class ModelDriver {
  ModelDriver(this.core, this.rng);

  final ReactionCore core;
  final math.Random rng;

  /// 這一步選的意圖（編號同 ReactionCore.expectedIntents）
  int intent = 0;

  /// 反應核心估的害怕程度
  double fear = 0;

  /// 這一步意圖的機率
  double prob = 1;

  int steps = 0;
  double _acc = 0;

  // ---- 0.1 秒的視窗 ----
  bool _stroked = false;
  BodyRegion? _region;
  double _speed = 0;
  bool _poke = false, _loud = false, _voice = false, _burst = false;
  double _sound = 0, _motion = 0;

  final List<double> x = List.filled(ReactionCore.expectedFeatures.length, 0);

  void reset() {
    core.reset();
    intent = 0;
    fear = 0;
    _acc = 0;
    _clear();
  }

  void _clear() {
    _stroked = false;
    _region = null;
    _speed = 0;
    _poke = _loud = _voice = _burst = false;
    _sound = _motion = 0;
  }

  /// 每幀呼叫（在 Simulator 把 sinceStroke 加上 dt 之後）
  void observe(double dt, Stimuli st) {
    if (st.strokeRegion != null && st.sinceStroke <= dt + 1e-6) {
      _stroked = true;
      _region = st.strokeRegion;
      _speed = st.strokeSpeed;
    }
    _poke |= st.poke;
    _loud |= st.loudOnset;
    _voice |= st.voiceNow;
    _burst |= st.motionBurst;
    _sound = math.max(_sound, st.soundLevel);
    _motion = math.max(_motion, st.motion);
  }

  /// 依 [model/petmodel/data.py] 的 features() 填特徵
  void fill(Stimuli st, Needs n, Traits t) {
    x.fillRange(0, x.length, 0);
    if (_stroked && _region != null) {
      x[_region!.index] = 1;
      x[6] = 1;
      x[7] = clampD(_speed / 100, 0, 2.5);
    }
    x[8] = _poke ? 1 : 0;
    x[9] = st.micOn ? 1 : 0;
    x[10] = st.micOn ? _sound : 0;
    x[11] = st.micOn && _loud ? 1 : 0;
    x[12] = st.micOn && _voice ? 1 : 0;
    x[13] = st.cameraOn ? 1 : 0;
    x[14] = st.cameraOn ? _motion : 0;
    x[15] = st.cameraOn && _burst ? 1 : 0;
    x[16] = n.fatigue;
    x[17] = n.boredom;
    x[18] = n.loneliness;
    x[19] = t.activity;
    x[20] = t.sociability;
    x[21] = t.fearfulness;
    x[22] = t.impulsiveness;
    x[23 + intent] = 1;
  }

  /// 每幀呼叫；滿 0.1 秒時跑一次反應核心並回傳 true
  bool step(double dt, Stimuli st, Needs n, Traits t) {
    observe(dt, st);
    _acc += dt;
    if (_acc < core.dt) return false;
    _acc = _acc > 2 * core.dt ? 0 : _acc - core.dt; // 卡頓很久就不補算
    fill(st, n, t);
    core.step(x);
    final p = core.probs(temperature: core.temperature);
    var r = rng.nextDouble();
    var pick = p.length - 1;
    for (var i = 0; i < p.length; i++) {
      r -= p[i];
      if (r <= 0) {
        pick = i;
        break;
      }
    }
    intent = pick;
    prob = p[pick];
    fear = core.fear;
    steps++;
    _clear();
    return true;
  }

  String get intentName => ReactionCore.expectedIntents[intent];
}
