import 'dart:ui';

/// Clamps saved desktop window rectangles into active display work areas so
/// unplugging a secondary monitor never leaves OASX stranded off-screen.
class WindowBoundsGuard {
  static const Size minSize = Size(800, 560);
  static const Size defaultSize = Size(1200, 800);

  /// Given a saved [savedRect] and available [workAreas] (primary display first),
  /// returns a safe visible rectangle guaranteed to sit inside a live display.
  static Rect clampToDisplays(Rect? savedRect, List<Rect> workAreas) {
    if (workAreas.isEmpty) {
      return Rect.fromLTWH(80, 60, defaultSize.width, defaultSize.height);
    }
    final primary = workAreas.first;
    if (savedRect == null || savedRect.width <= 0 || savedRect.height <= 0) {
      return _centeredIn(primary, defaultSize);
    }

    // Pick the display with the largest intersection area; fall back to primary.
    Rect target = primary;
    double bestArea = 0;
    for (final area in workAreas) {
      final inter = savedRect.intersect(area);
      if (!inter.isEmpty) {
        final areaSize = inter.width * inter.height;
        if (areaSize > bestArea) {
          bestArea = areaSize;
          target = area;
        }
      }
    }

    // Require at least 120x80 visible overlap to keep monitor; else snap to primary.
    final check = savedRect.intersect(target);
    if (check.isEmpty || check.width < 120 || check.height < 80) {
      return _centeredIn(primary, Size(
        savedRect.width.clamp(minSize.width, primary.width),
        savedRect.height.clamp(minSize.height, primary.height),
      ));
    }

    final width = savedRect.width.clamp(minSize.width, target.width);
    final height = savedRect.height.clamp(minSize.height, target.height);
    final left = savedRect.left.clamp(target.left, target.right - width);
    final top = savedRect.top.clamp(target.top, target.bottom - height);
    return Rect.fromLTWH(left, top, width, height);
  }

  static Rect _centeredIn(Rect area, Size size) {
    final w = size.width.clamp(minSize.width, area.width);
    final h = size.height.clamp(minSize.height, area.height);
    final left = area.left + (area.width - w) / 2;
    final top = area.top + (area.height - h) / 2;
    return Rect.fromLTWH(left, top, w, h);
  }
}
