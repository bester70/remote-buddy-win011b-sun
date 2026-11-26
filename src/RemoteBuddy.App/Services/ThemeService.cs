// Copyright (C) 2026 Remote Buddy Contributors
// SPDX-License-Identifier: GPL-3.0-only

using System.Windows;

namespace RemoteBuddy.App.Services;

/// <summary>
/// 日间 / 夜间配色切换。
///
/// 两套色板分别放在 Themes/Dark.xaml 和 Themes/Light.xaml，界面里所有颜色
/// 都用 DynamicResource 引用，所以切换时只要把合并字典整份换掉，WPF 会自己
/// 重新解析全部引用并重绘，不需要重建窗口，也不用重启程序。
/// </summary>
public static class ThemeService
{
    public const string Dark = "Dark";
    public const string Light = "Light";

    public static string Current { get; private set; } = Dark;

    /// <summary>主题切换完成时触发，参数为 Dark 或 Light。</summary>
    public static event Action<string>? Changed;

    public static string Normalize(string? theme) =>
        string.Equals(theme, Light, StringComparison.OrdinalIgnoreCase) ? Light : Dark;

    public static void Apply(string? theme, bool notify = true)
    {
        Application? app = Application.Current;
        if (app is null) return;

        Current = Normalize(theme);

        var dictionary = new ResourceDictionary
        {
            Source = new Uri($"pack://application:,,,/Themes/{Current}.xaml", UriKind.Absolute)
        };

        var merged = app.Resources.MergedDictionaries;
        if (merged.Count > 0)
        {
            merged[0] = dictionary;
        }
        else
        {
            merged.Add(dictionary);
        }

        if (notify) Changed?.Invoke(Current);
    }
}
