import 'package:flutter/material.dart';
import 'package:chinese_font_library/chinese_font_library.dart';

/// OASX 桌面版主题 · 阴阳师视觉
/// 墨底压画面，鎏金只做线与字，朱漆只做强调，成功态用青瓷。
/// 换肤只改这一个文件；页面用 Theme.of(context) 或 OasTone.of(context) 取色。
enum ColorSeed {
  baseColor('M3 Baseline', Color(0xff6750a4)),
  indigo('Indigo', Colors.indigo),
  blue('Blue', Colors.blue),
  teal('Teal', Colors.teal),
  green('Green', Colors.green),
  yellow('Yellow', Colors.yellow),
  orange('Orange', Colors.orange),
  deepOrange('Deep Orange', Colors.deepOrange),
  pink('Pink', Colors.pink);

  const ColorSeed(this.label, this.color);
  final String label;
  final Color color;
}

const Map<String, Color> colorSeedMap = {
  'M3 Baseline': Color(0xff6750a4),
  'Indigo': Colors.indigo,
  'Blue': Colors.blue,
  'Teal': Colors.teal,
  'Green': Colors.green,
  'Yellow': Colors.yellow,
  'Orange': Colors.orange,
  'Deep Orange': Colors.deepOrange,
  'Pink': Colors.pink
};

class OasTone {
  const OasTone({
    required this.bg,
    required this.surface,
    required this.surfaceAlt,
    required this.line,
    required this.ink,
    required this.inkSoft,
    required this.inkDim,
    required this.gold,
    required this.goldHi,
    required this.vermilion,
    required this.vermilionHi,
    required this.jade,
  });

  final Color bg;
  final Color surface;
  final Color surfaceAlt;
  final Color line;
  final Color ink;
  final Color inkSoft;
  final Color inkDim;
  final Color gold;
  final Color goldHi;
  final Color vermilion;
  final Color vermilionHi;
  final Color jade;

  /// 墨：默认暗底
  static const OasTone dark = OasTone(
    bg: Color(0xFF161311),
    surface: Color(0xFF252019),
    surfaceAlt: Color(0xFF2E2822),
    line: Color(0xFF3A3128),
    ink: Color(0xFFF0E8DA),
    inkSoft: Color(0xFFBCB2A2),
    inkDim: Color(0xFF8A8072),
    gold: Color(0xFFC69E5C),
    goldHi: Color(0xFFE4C68E),
    vermilion: Color(0xFFB23A2E),
    vermilionHi: Color(0xFFBA3E32),
    jade: Color(0xFF76948E),
  );

  /// 和纸：浅色版
  static const OasTone light = OasTone(
    bg: Color(0xFFF6EFE3),
    surface: Color(0xFFFFFDF8),
    surfaceAlt: Color(0xFFFBF3E6),
    line: Color(0xFFE6D6BD),
    ink: Color(0xFF2A201A),
    inkSoft: Color(0xFF5C4A3A),
    inkDim: Color(0xFF8A7561),
    gold: Color(0xFFB0803C),
    goldHi: Color(0xFFEAC98A),
    vermilion: Color(0xFFB03A2C),
    vermilionHi: Color(0xFFD9503F),
    jade: Color(0xFF2F8F6B),
  );

  static OasTone of(BuildContext context) =>
      Theme.of(context).brightness == Brightness.dark ? dark : light;
}

const double kRadiusCard = 12;
const double kRadiusControl = 8;
const double kRadiusPill = 999;

ThemeData _build(OasTone t, Brightness brightness) {
  final ColorScheme scheme = ColorScheme.fromSeed(
    seedColor: t.vermilion,
    brightness: brightness,
  ).copyWith(
    primary: t.gold,
    onPrimary: brightness == Brightness.dark
        ? const Color(0xFF241C12)
        : const Color(0xFF1E1710),
    secondary: t.vermilion,
    onSecondary: const Color(0xFFFFF7EE),
    surface: t.surface,
    onSurface: t.ink,
    surfaceContainerHighest: t.surfaceAlt,
    outline: t.line,
    outlineVariant: t.line,
    error: t.vermilion,
    onError: const Color(0xFFFFF7EE),
  );

  final ThemeData base = ThemeData(brightness: brightness, useMaterial3: true);
  final TextTheme tt = base.textTheme
      .apply(bodyColor: t.ink, displayColor: t.ink)
      .copyWith(
        bodyLarge: TextStyle(fontSize: 14, height: 1.45, color: t.ink),
        bodyMedium: TextStyle(fontSize: 13, height: 1.45, color: t.ink),
        bodySmall: TextStyle(fontSize: 11.5, height: 1.4, color: t.inkDim),
        titleLarge: TextStyle(
          fontSize: 20,
          fontWeight: FontWeight.w700,
          letterSpacing: 2,
          color: t.ink,
        ),
        titleMedium: TextStyle(
          fontSize: 16,
          fontWeight: FontWeight.w600,
          letterSpacing: 1,
          color: t.ink,
        ),
        labelLarge: TextStyle(fontSize: 13, color: t.inkSoft),
      );

  return base.copyWith(
    colorScheme: scheme,
    scaffoldBackgroundColor: t.bg,
    canvasColor: t.bg,
    dividerColor: t.line,
    textTheme: tt.apply(fontFamily: 'LatoLato').useSystemChineseFont(brightness),
    appBarTheme: AppBarTheme(
      backgroundColor: t.bg,
      surfaceTintColor: Colors.transparent,
      foregroundColor: t.ink,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(
        fontSize: 17,
        fontWeight: FontWeight.w700,
        letterSpacing: 2,
        color: t.ink,
      ),
    ),
    navigationRailTheme: NavigationRailThemeData(
      backgroundColor: t.bg,
      indicatorColor: t.gold.withOpacity(0.16),
      selectedIconTheme: IconThemeData(color: t.goldHi),
      unselectedIconTheme: IconThemeData(color: t.inkDim),
      selectedLabelTextStyle:
          TextStyle(color: t.goldHi, fontSize: 12, letterSpacing: 1),
      unselectedLabelTextStyle: TextStyle(color: t.inkDim, fontSize: 12),
    ),
    cardTheme: CardTheme(
      color: t.surface,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(kRadiusCard),
        side: BorderSide(color: t.line),
      ),
    ),
    dialogTheme: DialogTheme(
      backgroundColor: t.surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(kRadiusCard),
        side: BorderSide(color: t.line),
      ),
    ),
    dividerTheme: DividerThemeData(color: t.line, thickness: 1, space: 1),
    inputDecorationTheme: InputDecorationTheme(
      isDense: true,
      filled: true,
      fillColor: t.surfaceAlt,
      labelStyle: TextStyle(color: t.inkDim, fontSize: 12),
      hintStyle: TextStyle(color: t.inkDim.withOpacity(0.7), fontSize: 12),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(kRadiusControl),
        borderSide: BorderSide(color: t.line),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(kRadiusControl),
        borderSide: BorderSide(color: t.gold, width: 1.4),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: t.vermilion,
        foregroundColor: const Color(0xFFFFF7EE),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(kRadiusControl),
        ),
        textStyle: const TextStyle(fontSize: 13, letterSpacing: 1),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: t.ink,
        side: BorderSide(color: t.line),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(kRadiusControl),
        ),
      ),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (Set<WidgetState> s) =>
            s.contains(WidgetState.selected) ? t.goldHi : t.inkDim,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (Set<WidgetState> s) => s.contains(WidgetState.selected)
            ? t.gold.withOpacity(0.45)
            : t.surfaceAlt,
      ),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: t.surfaceAlt,
      side: BorderSide(color: t.line),
      labelStyle: TextStyle(color: t.inkSoft, fontSize: 11.5),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(kRadiusPill),
      ),
    ),
    progressIndicatorTheme: ProgressIndicatorThemeData(
      color: t.gold,
      linearTrackColor: t.surfaceAlt,
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: t.surfaceAlt,
      contentTextStyle: TextStyle(color: t.ink, fontSize: 12.5),
      behavior: SnackBarBehavior.floating,
    ),
    tooltipTheme: TooltipThemeData(
      decoration: BoxDecoration(
        color: t.surfaceAlt,
        borderRadius: BorderRadius.circular(kRadiusControl),
        border: Border.all(color: t.line),
      ),
      textStyle: TextStyle(color: t.ink, fontSize: 11.5),
    ),
    scrollbarTheme: ScrollbarThemeData(
      thumbColor: WidgetStatePropertyAll<Color>(t.line),
    ),
    splashColor: t.gold.withOpacity(0.08),
    highlightColor: t.gold.withOpacity(0.04),
  );
}

final ThemeData lightTheme = _build(OasTone.light, Brightness.light);
final ThemeData darkTheme = _build(OasTone.dark, Brightness.dark);
