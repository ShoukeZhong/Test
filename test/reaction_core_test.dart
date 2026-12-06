import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:pet_overlay/sim/brain.dart';
import 'package:pet_overlay/sim/model_driver.dart';
import 'package:pet_overlay/sim/needs.dart';
import 'package:pet_overlay/sim/profile.dart';
import 'package:pet_overlay/sim/reaction_core.dart';
import 'package:pet_overlay/sim/simulator.dart';
import 'package:pet_overlay/sim/stimuli.dart';

ReactionCore loadCore() => ReactionCore.fromBytes(
      File('assets/models/reaction_core.json').readAsStringSync(),
      ByteData.sublistView(File('assets/models/reaction_core.bin').readAsBytesSync()),
    );

void main() {
  test('Dart forward pass matches PyTorch (golden from model/export.py)', () {
    final core = loadCore();
    expect(core.paramCount, greaterThan(70000));
    final g = jsonDecode(File('test/fixtures/reaction_core_golden.json').readAsStringSync()) as Map<String, dynamic>;
    final xs = (g['x'] as List).cast<List>();
    final logits = (g['logits'] as List).cast<List>();
    final fear = (g['fear'] as List).cast<num>();
    var worst = 0.0;
    for (var t = 0; t < xs.length; t++) {
      core.step([for (final v in xs[t]) (v as num).toDouble()]);
      for (var i = 0; i < core.logits.length; i++) {
        worst = math.max(worst, (core.logits[i] - (logits[t][i] as num)).abs());
      }
      worst = math.max(worst, (core.fear - fear[t]).abs());
    }
    // float32 累加順序不同，誤差在 1e-4 等級
    expect(worst, lessThan(2e-3), reason: 'max abs diff $worst over ${xs.length} steps');
  });

  test('feature layout: stroking the cheek of a calm cat', () {
    final d = ModelDriver(loadCore(), math.Random(1));
    final st = Stimuli()
      ..micOn = true
      ..soundLevel = 0.2
      ..strokeRegion = BodyRegion.cheek
      ..strokeSpeed = 40
      ..sinceStroke = 1 / 60;
    d.observe(1 / 60, st);
    d.fill(st, Needs(), Traits.base());
    final f = ReactionCore.expectedFeatures;
    expect(d.x[f.indexOf('touch_cheek')], 1);
    expect(d.x[f.indexOf('touch_stroking')], 1);
    expect(d.x[f.indexOf('touch_speed')], closeTo(0.4, 1e-9));
    expect(d.x[f.indexOf('sound_level')], closeTo(0.2, 1e-9));
    expect(d.x[f.indexOf('cam_on')], 0);
    expect(d.x[f.indexOf('prev_rest')], 1);
  });

  test('model brain: a long cheek stroke on a friendly cat is enjoyed', () {
    // 和 model/petmodel/scenarios.py 的「親人的貓，慢慢摸臉頰 10 秒」同一個情境，在 Dart 端整條跑一次
    final core = loadCore();
    var enjoyed = 0, total = 0;
    for (var seed = 0; seed < 20; seed++) {
      final sim = Simulator(traits: Traits(activity: 0.5, sociability: 0.85, fearfulness: 0.2, impulsiveness: 0.5), seed: seed);
      sim.needs
        ..fatigue = 0.3
        ..boredom = 0.3
        ..loneliness = 0.5;
      sim.brain.setModel(ModelDriver(core, sim.rng));
      for (var k = 0; k < 120; k++) {
        sim.step(1 / 60); // 2 秒什麼都沒發生
      }
      for (var k = 0; k < 600; k++) {
        sim.stim
          ..strokeRegion = BodyRegion.cheek
          ..strokeSpeed = 40
          ..sinceStroke = 0;
        sim.step(1 / 60);
        if (k > 30) {
          total++;
          if (sim.brain.act == Act.petted && sim.brain.modelIntent == 7) enjoyed++;
        }
      }
    }
    expect(enjoyed / total, greaterThan(0.6), reason: 'enjoyed ${(100 * enjoyed / total).round()}% of stroke frames');
  });
}
