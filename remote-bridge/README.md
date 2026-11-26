# remote-bridge —— G9N9N 011B 遥控器按键桥接

让 `REV&011B` 批次的 Google Chromecast 遥控器（G9N9N）在 Windows 上实现**全键可用**。

## 它解决什么问题

011B 固件发出的 HID 报告长度与设备描述符声明不一致，Windows HID 解析器校验失败后会**整包丢弃**，因此只有语音键能用，方向键、OK、返回、主页等按键全部无响应。

桥接程序在系统的 HID 解析之前读取原始报告，把被丢弃的按键按 Remote Buddy 里配置的映射重新执行一遍。

`REV&0110` 批次没有这个缺陷，由系统原生处理，**不需要**本工具。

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

看到 `REV&011b` 就是 011B 批次，需要本桥接工具；`REV&0110` 则不需要。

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

0110 批次若出现「按一下键触发两次」，把该键的 Usage 填入 `profiles.0110.skip` 即可。

## 开机自启动

在「任务计划程序」中创建任务：

- 触发器：登录时
- 操作：启动程序 `pythonw.exe`，参数为 `remote_bridge.py` 的完整路径，起始于 `remote-bridge` 目录
- 勾选「使用最高权限运行」

这样登录后桥接会静默常驻，配合 Remote Buddy 的开机自启即可全键可用。
