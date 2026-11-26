// Copyright (C) 2026 Remote Buddy Contributors
// SPDX-License-Identifier: GPL-3.0-only

using System.Windows;
using System.Windows.Media;

namespace RemoteBuddy.App.Services;

/// <summary>
/// 日间/夜间配色切换。
///
/// 颜色写在 App.xaml 里：每个色值有一个 Col_XXXXXX 的 Color 资源，还有一个
/// C_XXXXXX 的 SolidColorBrush 用 DynamicResource 指向它。这里只改写
/// Col_XXXXXX 的数值 —— Color 变化会沿 Brush 传下去，所有引用同一个 Brush
/// 的控件都会自动重绘，不需要重建窗口。
/// </summary>
public static class ThemeService
{
    public const string Dark = "Dark";
    public const string Light = "Light";

    private static readonly Dictionary<string, string> LightValues = new()
    {
        ["Col_007ACC"] = "0B62A8",
        ["Col_0098FF"] = "1F7FD1",
        ["Col_00CC66"] = "0B7A43",
        ["Col_00E676"] = "0E8A4C",
        ["Col_111111"] = "E4E8EE",
        ["Col_15281C"] = "EDF8F2",
        ["Col_1A1D20"] = "F7F8FA",
        ["Col_1C1D20"] = "F1F3F6",
        ["Col_1C1E22"] = "F7F8FA",
        ["Col_1C3827"] = "E8F7EF",
        ["Col_1D1F23"] = "FAFBFC",
        ["Col_1D4E7C"] = "E3EFFB",
        ["Col_1E1E1E"] = "F2F3F6",
        ["Col_1E2024"] = "F5F7FA",
        ["Col_1F2328"] = "F7F8FA",
        ["Col_203C3A"] = "E6F5F1",
        ["Col_222222"] = "E4E8EE",
        ["Col_22252A"] = "F7F8FA",
        ["Col_223344"] = "E8F1FA",
        ["Col_242629"] = "F5F7FA",
        ["Col_24262A"] = "F7F8FA",
        ["Col_252526"] = "FFFFFF",
        ["Col_25272B"] = "F7F8FA",
        ["Col_25282E"] = "F5F7FA",
        ["Col_252A30"] = "F7F8FA",
        ["Col_292D35"] = "EFF2F6",
        ["Col_2B1D00"] = "FFF6E5",
        ["Col_2D2D30"] = "FFFFFF",
        ["Col_2D3036"] = "FFFFFF",
        ["Col_2D6A42"] = "A9DCC0",
        ["Col_333740"] = "E4E8EE",
        ["Col_333842"] = "EDF0F4",
        ["Col_382326"] = "FDECEA",
        ["Col_383B42"] = "DFE4EA",
        ["Col_3D2E18"] = "FFF6E5",
        ["Col_3E3E42"] = "DDE2E8",
        ["Col_3E4249"] = "DFE4EA",
        ["Col_41776B"] = "8FC7B8",
        ["Col_44FF88"] = "0B7A43",
        ["Col_455060"] = "BFC7D2",
        ["Col_466A8D"] = "9CC3E4",
        ["Col_4A5260"] = "C8CFD8",
        ["Col_4DA6FF"] = "0A5FB0",
        ["Col_555555"] = "C2C8D0",
        ["Col_663333"] = "D9A5A2",
        ["Col_666666"] = "8A9099",
        ["Col_82C4FF"] = "0B62A8",
        ["Col_83D8C4"] = "127A64",
        ["Col_888888"] = "A0A6B0",
        ["Col_88C5FF"] = "0B62A8",
        ["Col_88CCFF"] = "0A5FB0",
        ["Col_8A5A1A"] = "D9A257",
        ["Col_A9D7FF"] = "0B62A8",
        ["Col_AAAAAA"] = "5B6270",
        ["Col_AAB1BE"] = "78808C",
        ["Col_B87A28"] = "C08A3E",
        ["Col_C1F4E7"] = "0F6B58",
        ["Col_CCCCCC"] = "3A3F47",
        ["Col_D07578"] = "D98883",
        ["Col_E67E22"] = "C2650A",
        ["Col_FF4444"] = "B3261E",
        ["Col_FF6666"] = "B3261E",
        ["Col_FF9900"] = "E08A00",
        ["Col_FFB347"] = "8A5A00",
        ["Col_FFCC66"] = "8A5A00",
        ["Col_FFD0D0"] = "B3261E",
        ["Col_FFD480"] = "8A5A00",
        ["Col_FFFFFF"] = "1A1D21",
        ["Col_AccentButton"] = "0B62A8",
        ["Col_AccentHover"] = "D3E5F8",
        ["Col_WarningButton"] = "B87418",
    };

    private static readonly Dictionary<string, Color> DarkValues = new();
    private static bool _captured;

    public static string Current { get; private set; } = Dark;

    /// <summary>主题切换完成时触发，参数为 Dark 或 Light。</summary>
    public static event Action<string>? Changed;

    public static string Normalize(string? theme) =>
        string.Equals(theme, Light, StringComparison.OrdinalIgnoreCase) ? Light : Dark;

    public static void Apply(string? theme, bool notify = true)
    {
        var res = Application.Current?.Resources;
        if (res == null) return;

        // 首次切换前先把 XAML 里的深色原值记下来，切回夜间时用它还原
        if (!_captured)
        {
            foreach (string key in LightValues.Keys)
            {
                if (res[key] is Color c) DarkValues[key] = c;
            }
            _captured = true;
        }

        Current = Normalize(theme);
        bool light = Current == Light;

        foreach (KeyValuePair<string, string> pair in LightValues)
        {
            if (light)
            {
                res[pair.Key] = (Color)ColorConverter.ConvertFromString("#" + pair.Value);
            }
            else if (DarkValues.TryGetValue(pair.Key, out Color dark))
            {
                res[pair.Key] = dark;
            }
        }

        if (notify) Changed?.Invoke(Current);
    }
}
