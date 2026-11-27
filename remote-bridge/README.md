# remote-bridge —— G9N9N 011B 遥控器按键桥接（可选兜底）

**大多数情况下你不需要安装它。** Remote Buddy 以管理员身份运行时，会通过 BthPort ETW 通道直接解码遥控器的 HID over GATT 通知，`REV&011B` 批次的全部按键（方向、OK、返回、主页、菜单、音量、播放暂停、电源等）都能正常触发映射，安装后即开箱可用。

本工具是**兜底方案**，只在下列情况才需要：

- Remote Buddy 没有以管理员身份运行，ETW 通道拿不到内核事件，普通按键全部无响应；
- 个别按键确实不触发（ETW 事件未命中该 Usage）；
- 想用 `--learn` 查看遥控器实际发出的原始 Usage 码，做映射排查。

## 它解决什么问题

011B 固件发出的 HID 报告长度与设备描述符声明不一致，Windows HID 解析器校验失败后会**整包丢弃**，因此在系统原生链路上只有语音键能用。桥接程序在系统 HID 解析之前读取原始报告，把按键按 Remote Buddy 里配置的映射补执行一遍。

> ⚠️ **不要和 Remote Buddy 同时处理同一按键**：两套通道各执行一次，会让 Win+D、Alt+Tab 这类切换型快捷键「切过去又切回来」。仓库提供的 `device_profiles.json` 已把 011B 的 18 个 Usage 全部写入 `skip`（即桥接默认不注入任何按键），仅在你明确需要兜底时再按下方说明逐个移除。

`REV&0110` 批次没有该缺陷，系统原生即可解析，**不需要**本工具。

## 如何确认自己的遥控器是不是 011B

遥控器需先在 Windows 蓝牙设置里**完成配对**（配对过一次即可，不必保持连接），注册表里才会有它的记录。以下任一种方式都能查到固件版本。

### 方式一：注册表（最直接）

1. `Win + R` 输入 `regedit` 回车；
2. 定位到 `HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Enum\BTHLEDEVICE`；
3. 在下面找名称中包含 `REV&` 的子键，键名里的 `REV&xxxx` 就是固件版本，末尾 12 位是遥控器的蓝牙地址。

> 同一只遥控器会在多个蓝牙服务 UUID 下各有一条子键（`00001812` 是 HID over GATT），版本号相同，任选一条查看即可。

键名示例：

```text
{00001812-0000-1000-8000-00805f9b34fb}_Dev_VID&0218d1_PID&9450_REV&011b_b585d046eee6
                                                          └── 011B ──┘  └─ 蓝牙地址 ─┘
```

看到 `REV&011b` 就是 011B 批次（本节只用于确认版本；011B 在 Remote Buddy 下默认已全键可用，无需安装本工具）。

### 方式二：PowerShell 一行命令

```powershell
Get-ChildItem "HKLM:\SYSTEM\CurrentControlSet\Enum\BTHLEDEVICE" |
  Where-Object PSChildName -match 'REV&' |
  Where-Object PSChildName -match 'REV&([0-9A-Fa-f]{4})_([0-9A-Fa-f]{12})' |
  ForEach-Object { "REV&{0}  地址 …{1}" -f $Matches[1], $Matches[2].Substring(6) } |
  Select-Object -Unique
```

输出一行 `REV&011b  地址 …XXXXXX` 即为 011B。若没有任何输出，说明还没有配对过遥控器，或电脑上只有非谷歌遥控器。

### 方式三：桥接自带检测

需已安装 Python 与 `frida`（见下方「依赖」）。

```bat
python remote_bridge.py --dump
```

第一行会输出检测到的固件版本，例如：

```text
# 检测到已配对的谷歌遥控器：REV&011B（地址 …46EEE6）
```

运行 `python remote_bridge.py` 常驻时，启动日志也会打印同样的信息。

### 常见表现（仅作参考）

如果遥控器已配对、语音键能正常唤起录音，但方向键、OK、返回等按键**完全没反应**，基本可以判定是 011B 批次；反之如果普通按键大多可用，说明是 0110 批次或系统已能直接解析。最终仍以注册表或桥接自检的输出为准。

## 依赖

- Windows 10 / 11，**管理员权限**（需要附加系统进程）
- Python 3.10 及以上
- `frida` 模块：

```bat
pip install frida
```

## 使用

先让 Remote Buddy 正常运行并配好按键映射（桥接的唯一映射来源是 Remote Buddy 的配置文件 `%APPDATA%\RemoteBuddy\config.json`，在界面里改映射会热重载生效）。

```bat
python remote_bridge.py                 :: 常驻运行
python remote_bridge.py --learn         :: 只打印 usage 码，不执行动作（用于确认按键是否被抓到）
python remote_bridge.py --dump          :: 打印当前读到的映射表后退出（自检用）
python remote_bridge.py --test Up       :: 手动执行一次某个按键的动作
```

日志写入同目录的 `bridge.log`。

## 固件版本选择

`device_profiles.json`：

| 字段 | 说明 |
| :--- | :--- |
| `active` | `auto`（默认，按注册表里的固件版本自动判断）/ `011B` / `0110` |
| `profiles.<版本>.skip` | 由 Remote Buddy 原生处理、桥接不要重复注入的按键 Usage（十六进制，如 `0x0042`） |

仓库默认把 011B 的全部 18 个 Usage 都填在 `skip` 里，也就是**桥接运行着但不注入任何按键**——这是经过实机验证的稳妥配置。

确实需要兜底时（例如 Remote Buddy 未提权、某个键完全没反应），做法是把对应按键的 Usage 从 `skip` 数组里删掉再重启桥接：

| 远程按键 | Usage |
| :--- | :--- |
| 方向键 ↑ ↓ ← → | `0x0042` `0x0043` `0x0044` `0x0045` |
| OK | `0x0041` |
| 返回 | `0x0224` |
| 主页 | `0x0223` |
| 菜单 | `0x0221` |
| YouTube / Netflix / 自定义 | `0x0077` `0x0078` `0x0079` |
| 输入源 | `0x0189`（部分批次为 `0x0089`） |
| 播放暂停 | `0x00CD` |
| 音量加 / 减 / 静音 | `0x00E9` `0x00EA` `0x00E2` |
| 电源 | `0x019E` |

0110 批次若出现「按一下键触发两次」，把该键的 Usage 填入 `profiles.0110.skip` 即可。

## 开机自启动（仅在确实需要兜底时）

在「任务计划程序」中创建任务：

- 触发器：登录时
- 操作：启动程序 `pythonw.exe`，参数为 `remote_bridge.py` 的完整路径，起始于 `remote-bridge` 目录
- 勾选「使用最高权限运行」

如果 Remote Buddy 本身已经能以管理员身份全键工作，就不要配置这一项——多余的后台进程只会增加排查复杂度。
