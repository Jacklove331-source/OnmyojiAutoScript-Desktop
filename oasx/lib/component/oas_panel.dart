import 'package:flutter/material.dart';
import 'package:oasx/config/theme.dart';

class OasPanel extends StatelessWidget {
  const OasPanel(
      {super.key,
      required this.title,
      required this.icon,
      required this.child,
      this.trailing,
      this.padding = const EdgeInsets.all(14)});

  final String title;
  final IconData icon;
  final Widget child;
  final Widget? trailing;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) {
    final tone = OasTone.of(context);
    return Container(
      decoration: BoxDecoration(
          color: tone.surface,
          border: Border.all(color: tone.gold.withOpacity(.42)),
          borderRadius: BorderRadius.circular(8)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(14, 12, 14, 10),
          child: Row(children: [
            Icon(icon, size: 19, color: tone.gold),
            const SizedBox(width: 8),
            Expanded(
                child: Text(title,
                    style: TextStyle(
                        fontFamily: 'KaiTi',
                        fontSize: 19,
                        fontWeight: FontWeight.w700,
                        color: tone.ink))),
            if (trailing != null) trailing!,
          ]),
        ),
        Divider(height: 1, indent: 14, endIndent: 14, color: tone.line),
        Padding(padding: padding, child: child),
      ]),
    );
  }
}

class OasPaper extends StatelessWidget {
  const OasPaper({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) => RepaintBoundary(
      child: CustomPaint(
          painter: _PaperPainter(OasTone.of(context)), child: child));
}

class _PaperPainter extends CustomPainter {
  _PaperPainter(this.tone);
  final OasTone tone;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawRect(Offset.zero & size, Paint()..color = tone.bg);
    final grain = Paint()
      ..color = tone.gold.withOpacity(.055)
      ..strokeWidth = .7;
    for (double y = 7; y < size.height; y += 13) {
      for (double x = 5; x < size.width; x += 29) {
        final shift = (y.toInt() % 7).toDouble();
        canvas.drawLine(
            Offset(x + shift, y), Offset(x + shift + 3, y + 1), grain);
      }
    }
    canvas.drawCircle(Offset(size.width - 185, 46), 39,
        Paint()..color = tone.gold.withOpacity(.10));
    final branch = Path()
      ..moveTo(size.width - 20, 0)
      ..quadraticBezierTo(size.width - 62, 45, size.width - 138, 64)
      ..moveTo(size.width - 67, 38)
      ..lineTo(size.width - 70, 11);
    canvas.drawPath(
        branch,
        Paint()
          ..color = tone.inkSoft.withOpacity(.24)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2);
    final blossom = Paint()..color = tone.vermilion.withOpacity(.28);
    for (final point in [
      Offset(size.width - 47, 29),
      Offset(size.width - 72, 34),
      Offset(size.width - 103, 53),
      Offset(size.width - 71, 14),
    ]) {
      canvas.drawCircle(point, 3, blossom);
      canvas.drawCircle(point + const Offset(4, -3), 2, blossom);
    }
  }

  @override
  bool shouldRepaint(_PaperPainter oldDelegate) => oldDelegate.tone != tone;
}
