import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

/// A small vector panorama. The observatory is anchored to the right edge,
/// leaving clear space for the instance details as the window narrows.
class Skyline extends CustomPainter {
  const Skyline();

  @override
  void paint(Canvas c, Size size) {
    final bounds = Offset.zero & size;
    c.clipRect(bounds);
    c.drawRect(
      bounds,
      Paint()
        ..shader = const LinearGradient(
          colors: [Color(0xffebf9fb), Color(0xffc0ecf5), Color(0xff87d4f7)],
        ).createShader(bounds),
    );
    final scale = math.min(size.height / 184, size.width / 510);
    c.save();
    c.translate(size.width - 760 * scale, size.height - 184 * scale);
    c.scale(scale);
    void poly(int color, List<double> p) {
      final path = Path()..moveTo(p[0], p[1]);
      for (int i = 2; i < p.length; i += 2) {
        path.lineTo(p[i], p[i + 1]);
      }
      c.drawPath(path..close(), Paint()..color = Color(color));
    }

    void line(
      int color,
      double x,
      double y,
      double u,
      double v, [
      double width = 1,
    ]) {
      c.drawLine(
        Offset(x, y),
        Offset(u, v),
        Paint()
          ..color = Color(color)
          ..strokeWidth = width,
      );
    }

    void rect(int color, double x, double y, double w, double h) {
      c.drawRect(Rect.fromLTWH(x, y, w, h), Paint()..color = Color(color));
    }

    void circle(int color, double x, double y, double r) {
      c.drawCircle(Offset(x, y), r, Paint()..color = Color(color));
    }

    const white = 0xffffffff;
    final haze = Rect.fromLTWH(0, 0, 760, 184);
    c.drawRect(
      haze,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0x0087d4f7), Color(0xc6f8ffff), Color(0xfffff4d3)],
          stops: [0, 0.61, 1],
        ).createShader(haze),
    );
    for (final r in [80.0, 60.0, 44.0]) {
      circle(0x32ffffff, 407, 79, r);
    }
    circle(0xfffffdf0, 407, 79, 31);
    for (final (x, y, w) in [
      (145.0, 61.0, 172.0),
      (654.0, 43.0, 142.0),
      (330.0, 86.0, 114.0),
      (265.0, 32.0, 77.0),
    ]) {
      poly(0xaaffffff, [
        x,
        y,
        x + w * .27,
        y - 3,
        x + w * .52,
        y - 4,
        x + w * .74,
        y - 12,
        x + w * .65,
        y - 5,
        x + w,
        y,
        x + w * .49,
        y - 1,
      ]);
    }
    for (final i in [0, 1, 2]) {
      line(
        0xbaffffff,
        205 + i * 15,
        104 + i * 1.4,
        463 + i * 17,
        -6,
        i == 0 ? 1.8 : .55,
      );
    }
    const ice = 0xffeffcfe;
    poly(0xffafdaef, [
      0,
      170,
      260,
      87,
      320,
      111,
      390,
      83,
      417,
      111,
      447,
      94,
      495,
      122,
      665,
      54,
      724,
      87,
      760,
      62,
      760,
      188,
      0,
      188,
    ]);
    poly(ice, [362, 94, 390, 83, 417, 111, 389, 92, 375, 97, 384, 89]);
    poly(ice, [
      578,
      89,
      666,
      53,
      722,
      86,
      677,
      69,
      692,
      85,
      660,
      65,
      645,
      77,
      650,
      66,
      616,
      82,
      626,
      75,
    ]);
    poly(0xff8dc5e1, [
      90,
      190,
      193,
      110,
      239,
      128,
      314,
      72,
      374,
      124,
      428,
      104,
      510,
      166,
      690,
      84,
      760,
      132,
      760,
      190,
    ]);
    poly(0xfffaffff, [
      215,
      146,
      314,
      72,
      373,
      124,
      324,
      95,
      347,
      118,
      314,
      90,
      297,
      111,
      296,
      98,
      269,
      132,
      274,
      113,
    ]);
    poly(0xffd1eff6, [
      299,
      117,
      314,
      90,
      309,
      118,
      325,
      102,
      351,
      139,
      312,
      123,
      280,
      149,
    ]);
    poly(0xff67abcf, [
      270,
      190,
      361,
      142,
      394,
      149,
      486,
      92,
      566,
      137,
      652,
      105,
      710,
      125,
      760,
      83,
      760,
      190,
    ]);
    poly(ice, [
      400,
      146,
      486,
      92,
      519,
      119,
      488,
      105,
      475,
      118,
      476,
      110,
      450,
      137,
      458,
      118,
    ]);
    poly(0xffd8f1f7, [
      663,
      131,
      760,
      83,
      760,
      106,
      744,
      110,
      750,
      97,
      728,
      114,
      730,
      106,
    ]);
    // A suspension bridge crosses the glacial valley.
    for (int i = 0; i < 3; i++) {
      final x = 350 + i * 60.0, y = 163 - i * 12.0;
      line(0xff639fbb, x, y, x, y + 41, 5);
      line(ice, x - 2, y, x - 2, y + 40, 1);
      line(0xff8fbed0, x, y, x + 24, y + 36, 2);
    }
    line(0xff5393ad, 245, 187, 562, 122, 7);
    line(white, 245, 183, 562, 118, 2);
    line(0xffb6dbe6, 245, 180, 562, 115, .9);
    for (var i = 0; i < 32; i++) {
      line(white, 309 + i * 7, 167 - i * 1.44, 309 + i * 7, 171 - i * 1.44, .8);
    }
    // Snow, shadow planes and rock strata.
    poly(0xff4887a5, [
      390,
      185,
      472,
      154,
      523,
      119,
      610,
      110,
      692,
      134,
      760,
      144,
      760,
      185,
    ]);
    poly(0xff95d7e5, [
      385,
      185,
      472,
      150,
      508,
      124,
      549,
      123,
      514,
      142,
      500,
      164,
      488,
      160,
      450,
      185,
    ]);
    poly(0xffcfeff3, [
      380,
      185,
      465,
      149,
      498,
      125,
      560,
      116,
      527,
      134,
      491,
      139,
      475,
      156,
      477,
      150,
      440,
      166,
      420,
      184,
    ]);
    poly(0xff2f718e, [
      495,
      185,
      563,
      123,
      595,
      121,
      571,
      169,
      587,
      157,
      580,
      185,
    ]);
    poly(0xffd3eff2, [534, 159, 568, 123, 605, 119, 570, 141, 575, 133]);
    poly(0xff337691, [
      600,
      185,
      620,
      128,
      678,
      135,
      703,
      158,
      748,
      153,
      760,
      160,
      760,
      185,
    ]);
    poly(0xffbde7ee, [
      615,
      124,
      661,
      125,
      698,
      145,
      750,
      146,
      714,
      153,
      669,
      144,
      691,
      168,
      649,
      140,
      634,
      157,
    ]);
    // Terraced station and central spire.
    const shadow = 0xff5798b5, glass = 0xff276485, rim = 0xff9fd4e6;
    for (final (x, y, w) in [
      (518.0, 86.0, 14.0),
      (538.0, 75.0, 23.0),
      (607.0, 78.0, 14.0),
      (631.0, 93.0, 9.0),
    ]) {
      rect(shadow, x, y, w, 37);
      rect(ice, x, y, w * .6, 36);
      rect(white, x - 2, y - 1, w + 4, 3);
      line(shadow, x + w / 2, y - 2, x + w / 2, y - 20);
      rect(glass, x + 2, y + 5, w * .45, 3);
    }
    poly(white, [
      549,
      103,
      562,
      61,
      573,
      54,
      577,
      19,
      582,
      47,
      593,
      62,
      608,
      103,
    ]);
    poly(shadow, [578, 29, 582, 47, 594, 62, 608, 103, 581, 98]);
    poly(glass, [570, 96, 577, 39, 579, 94]);
    line(white, 577, 37, 577, 8, 1.4);
    line(white, 582, 49, 582, 24, .9);
    line(white, 567, 58, 567, 38);
    circle(white, 577, 10, 2.2);
    for (final (x, y, w, h) in [
      (575.0, 63.0, 26.0, 7.0),
      (576.0, 89.0, 68.0, 14.0),
      (574.0, 109.0, 93.0, 16.0),
    ]) {
      poly(glass, [
        x - w,
        y,
        x + w,
        y,
        x + w * .77,
        y + h,
        x,
        y + h + 6,
        x - w * .78,
        y + h,
      ]);
      poly(shadow, [x - w, y, x, y + 7, x, y + h + 6, x - w * .78, y + h]);
      for (int j = -7; j <= 7; j++) {
        rect(0xff9be7fb, x + w * j * .1, y + h * .63, w * .048, 2);
      }
      poly(rim, [x - w, y, x, y - 7, x + w, y, x, y + 10]);
      poly(white, [x - w - 6, y - 3, x, y - 9, x + w + 5, y - 3, x, y + 4]);
      rect(white, x - w, y, w * .11, h + 4);
      rect(ice, x - w * .68, y + 2, w * .09, h + 4);
      rect(ice, x + w * .68, y + 2, w * .09, h + 4);
      rect(shadow, x + w * .75, y + 2, 3, h + 4);
    }
    poly(ice, [552, 119, 567, 104, 574, 70, 581, 104, 599, 125, 576, 138]);
    poly(rim, [574, 70, 581, 104, 599, 125, 576, 138]);
    poly(0xffffbd58, [575, 98, 581, 110, 575, 122, 569, 110]);
    for (final (x, y) in [(531.0, 79.0), (620.0, 78.0), (656.0, 100.0)]) {
      line(white, x, y, x + 2, y - 36, 1.5);
    }
    c.save();
    c.translate(575, 51);
    c.rotate(-.16);
    for (final r in [60.0, 78.0, 154.0]) {
      c.drawOval(
        Rect.fromCenter(center: Offset.zero, width: r * 2, height: r * .3),
        Paint()
          ..color = Color(r == 78 ? 0xfaffffff : 0x95ffffff)
          ..strokeWidth = r == 78 ? 2.4 : 1
          ..style = PaintingStyle.stroke,
      );
    }
    c.restore();
    // Foreground cliffs.
    poly(0xff1e6782, [
      567,
      185,
      665,
      165,
      700,
      142,
      722,
      138,
      760,
      116,
      760,
      185,
    ]);
    poly(0xff8dcbd9, [
      570,
      185,
      665,
      165,
      700,
      142,
      722,
      138,
      760,
      116,
      740,
      139,
      717,
      144,
      711,
      154,
      705,
      149,
      659,
      178,
      665,
      170,
    ]);
    poly(0xffc0e6ea, [717, 186, 760, 154, 760, 163]);
    for (final (x, y, r) in [
      (476.0, 31.0, 6.0),
      (454.0, 58.0, 3.0),
      (687.0, 37.0, 7.0),
      (711.0, 72.0, 3.0),
      (322.0, 48.0, 5.0),
      (524.0, 22.0, 3.0),
    ]) {
      poly(white, [
        x,
        y - r * 1.5,
        x + r * .25,
        y - r * .24,
        x + r,
        y,
        x + r * .22,
        y + r * .24,
        x,
        y + r * 1.5,
        x - r * .22,
        y + r * .24,
        x - r,
        y,
        x - r * .22,
        y - r * .24,
      ]);
    }
    c.restore();
    if (size.width < 500) {
      c.drawRect(
        bounds,
        Paint()
          ..shader = const LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [Color(0x00eaf9fb), Color(0xe8eaf9fb)],
            stops: [.34, .71],
          ).createShader(bounds),
      );
    }
    c.drawRect(
      bounds,
      Paint()
        ..shader = LinearGradient(
          colors: const [
            Color(0xffebf9fb),
            Color(0xffeaf9fb),
            Color(0x00eaf9fb),
          ],
          stops: [
            0,
            size.width < 450
                ? .58
                : size.width < 600
                ? .39
                : math.max(.3, 1 - 740 * scale / size.width),
            size.width < 600
                ? .79
                : math.max(.62, 1 - 400 * scale / size.width),
          ],
        ).createShader(bounds),
    );
  }

  @override
  bool shouldRepaint(Skyline oldDelegate) => false;
}
