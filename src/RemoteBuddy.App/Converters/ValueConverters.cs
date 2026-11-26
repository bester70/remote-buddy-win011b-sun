// Copyright (C) 2026 Remote Buddy Contributors
// SPDX-License-Identifier: GPL-3.0-only

using System.Globalization;
using System.Windows;
using System.Windows.Data;
using System.Windows.Media;
using RemoteBuddy.Core.Models;

namespace RemoteBuddy.App.Converters;

/// <summary>
/// 从 App.xaml 里取主题色 Brush。取到的是共享实例，主题切换时 Brush 内部的
/// Color 会被改写，所以这里不缓存副本，重绘即可看到新配色。
/// </summary>
internal static class ThemeBrush
{
    public static Brush Pick(string key) =>
        Application.Current?.TryFindResource(key) as Brush ?? Brushes.Transparent;
}

public sealed class BoolToBrushConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        return ThemeBrush.Pick(value is true ? "C_00CC66" : "C_666666");
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}

public sealed class BoolToConfiguredBrushConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        return ThemeBrush.Pick(value is true ? "C_4DA6FF" : "C_888888");
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

public sealed class MappingButtonStatusConverter : IMultiValueConverter
{
    public object Convert(object[] values, Type targetType, object? parameter, CultureInfo culture)
    {
        if (values[0] is not string tag || !Enum.TryParse<RemoteButton>(tag, out var button)) return "";
        if (button == RemoteButton.Voice) return "语音键";
        if (values[1] is RemoteButton selected && selected == button) return "当前选择";
        var mapping = (values[2] as IEnumerable<RemoteBuddy.App.ViewModels.MappingItemViewModel>)?
            .FirstOrDefault(item => item.Button == button);
        bool configured = mapping != null && (mapping.SingleClick.IsConfigured || mapping.DoubleClick.IsConfigured ||
            (mapping.LongPress.IsConfigured && mapping.LongPress.Action != ButtonActionType.ContinuousRepeat));
        return configured ? "已配置" : "未配置";
    }

    public object[] ConvertBack(object value, Type[] targetTypes, object? parameter, CultureInfo culture) =>
        throw new NotSupportedException();
}

public sealed class StringToVisibilityConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        return string.IsNullOrWhiteSpace(value as string) ? Visibility.Collapsed : Visibility.Visible;
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}
public sealed class BoolToScanTextConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        return value is true ? "⏹ 停止扫描" : "🔍 扫描设备";
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}
public sealed class BoolToVisibilityConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        bool b = value is true;
        if (parameter is string s && s.Equals("Inverse", StringComparison.OrdinalIgnoreCase))
        {
            b = !b;
        }
        return b ? Visibility.Visible : Visibility.Collapsed;
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}
public sealed class NullToVisibilityConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        bool notNull = value != null;
        if (parameter is string s && s.Equals("Inverse", StringComparison.OrdinalIgnoreCase))
        {
            notNull = !notNull;
        }
        return notNull ? Visibility.Visible : Visibility.Collapsed;
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}
public sealed class EqualValueToVisibilityConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        string? valStr = value?.ToString();
        string? paramStr = parameter?.ToString();
        bool match = string.Equals(valStr, paramStr, StringComparison.OrdinalIgnoreCase);
        return match ? Visibility.Visible : Visibility.Collapsed;
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}
public sealed class EqualValueToBrushConverter : IValueConverter
{
    // 支持两种用法：
    //   1) 直接给 ActiveBrush / InactiveBrush（静态，切换主题后不刷新，仅用于固定颜色）
    //   2) 给 ActiveKey / InactiveKey（推荐）：每次转换都从当前主题字典取色，日夜切换立即生效
    public Brush? ActiveBrush { get; set; }
    public Brush? InactiveBrush { get; set; }
    public string? ActiveKey { get; set; }
    public string? InactiveKey { get; set; }

    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        bool active = string.Equals(value?.ToString(), parameter?.ToString(), StringComparison.OrdinalIgnoreCase);
        if (active)
        {
            return ActiveKey is not null ? ThemeBrush.Pick(ActiveKey)
                 : ActiveBrush ?? ThemeBrush.Pick("C_1D4E7C");
        }
        return InactiveKey is not null ? ThemeBrush.Pick(InactiveKey)
             : InactiveBrush ?? Brushes.Transparent;
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

public sealed class EqualValueToBoolConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        string? valStr = value?.ToString();
        string? paramStr = parameter?.ToString();
        return string.Equals(valStr, paramStr, StringComparison.OrdinalIgnoreCase);
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        if (value is true && parameter is string paramStr)
        {
            var enumType = Nullable.GetUnderlyingType(targetType) ?? targetType;
            if (enumType.IsEnum && Enum.TryParse(enumType, paramStr, true, out var result))
            {
                return result;
            }
        }
        return Binding.DoNothing;
    }
}

public sealed class BatteryVisibilityConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        if (value is int level && level >= 0) return Visibility.Visible;
        return Visibility.Collapsed;
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

public sealed class EnumToDisplayNameConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        return value switch
        {
            ButtonActionType.None => "无动作",
            ButtonActionType.KeyboardShortcut => "模拟键盘快捷键",
            ButtonActionType.MediaControl => "多媒体控制",
            ButtonActionType.TextSnippet => "文本片段快速输入",
            ButtonActionType.ContinuousRepeat => "持续连发 (连按)",
            MediaCommand.None => "无",
            MediaCommand.PlayPause => "播放 / 暂停",
            MediaCommand.VolumeUp => "音量加 (+)",
            MediaCommand.VolumeDown => "音量减 (-)",
            MediaCommand.Mute => "静音",
            MediaCommand.NextTrack => "下一首",
            MediaCommand.PreviousTrack => "上一首",
            TargetInputTool.WeChatInput => "微信输入法",
            TargetInputTool.DoubaoInput => "豆包输入法 / 客户端",
            TargetInputTool.Chatterfly => "腾讯 Chatterfly",
            TargetInputTool.Typeless => "Typeless 智能转写",
            TargetInputTool.WindowsDictation => "Windows 语音听写 (Win+H)",
            TargetInputTool.Custom => "其他语音工具",
            VoiceTriggerMode.HoldToTalk => "按住说话 (Hold to Talk)",
            VoiceTriggerMode.ClickToToggle => "点按切换 (Click to Toggle)",
            _ => value?.ToString() ?? string.Empty
        };
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture) => throw new NotSupportedException();
}

public sealed class GainToDbTextConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        if (value is float gain && gain > 0.001f)
        {
            double db = Math.Round(20.0 * Math.Log10(gain));
            return db >= 0 ? $"+{db:0} dB" : $"{db:0} dB";
        }
        if (value is double dGain && dGain > 0.001)
        {
            double db = Math.Round(20.0 * Math.Log10(dGain));
            return db >= 0 ? $"+{db:0} dB" : $"{db:0} dB";
        }
        return "0 dB";
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}

public sealed class BoolToConnectionTextConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        bool isConnected = value is bool b && b;
        return isConnected ? "已连接" : "未连接";
    }

    public object ConvertBack(object? value, Type targetType, object? parameter, CultureInfo culture)
    {
        throw new NotSupportedException();
    }
}
