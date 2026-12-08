# TRAE Windows 客户端自动领积分

基于 TRAE Windows 桌面客户端登录态的每日签到脚本。**静默运行，不弹窗、不用浏览器、不模拟鼠标点击。**

复用客户端已保存的登录凭据，调用与客户端「每日签到 → 去签到」相同的后端接口，完成签到状态查询和积分领取。

> ⚠️ 本项目仅供本人账号使用。使用前请阅读文末「合规与风险声明」。

## 特性

- ✅ 完全静默：无控制台弹窗、无浏览器窗口、无需鼠标操作
- ✅ 自动识别 `Trae CN` / `TRAE SOLO CN` 存储目录
- ✅ 只读登录态，不修改、不上传客户端文件
- ✅ 幂等：已签到自动跳过，重复执行不会重复领取
- ✅ 限流自动重试（业务码 9074）
- ✅ 日志记录时间、签到状态和积分余额
- ✅ `--verify` 安全验证模式，只查询不领取

## 工作原理

```text
Windows 定时任务（pythonw 后台）
        │
        ▼
读取 %APPDATA%\Trae CN\User\globalStorage\storage.json
        │  取 iCubeAuthInfo://icube.cloudide 加密串
        ▼
AES-128-CBC 解密（SHA512 派生 key/iv）
        │  得到 token、userId、userRegion
        ▼
读取 %APPDATA%\Trae CN\aha\TinyStorage
        │  同一算法解出真实 device_id
        ▼
POST checkin_credits/status 查询今日签到状态
        │
        ├─ 已签到 → 跳过
        │
        └─ 未签到 → POST checkin_credits/claim 领取
                          │
                          ▼
                 结果写入 checkin.log
```

脚本使用的接口与客户端自身调用一致：

| 用途 | 方法 | 路径 |
|---|---|---|
| 查询签到状态 | POST | `/trae/api/v2/ug/checkin_credits/status` |
| 领取签到积分 | POST | `/trae/api/v2/ug/checkin_credits/claim` |
| 查询可用积分 | POST | `/trae/api/v2/pay/ide_user_ent_usage` |

请求携带 `Authorization: Cloud-IDE-JWT <token>`、`x-device-id`、`x-user-id` 等客户端真实凭据。

## 前置条件

1. Windows 10 / 11
2. 已安装并登录 **TRAE 国内版桌面客户端**
3. Python 3.10 或更高版本

> 不需要安装 TRAE CLI，也不需要 Playwright。

## 快速开始

### 1. 安装依赖

```bat
setup.bat
```

或手动执行：

```bat
python -m pip install -r requirements.txt
```

### 2. 验证登录态（推荐）

```bat
python checkin.py --verify
```

预期输出类似：

```text
[2026-12-08 15:48:38] TOKEN_OK device=True uid=True
[2026-12-08 15:48:38] ALREADY_CHECKED credits=100 extra=100
[2026-12-08 15:48:38] BALANCE=xxx
```

`--verify` 模式只解密并查询状态，**不会领取**。

### 3. 手动签到

```bat
python checkin.py
```

未签到则自动领取，已签到则跳过。

## 设置每日定时任务

以管理员身份打开 PowerShell：

```powershell
$pythonw = (Get-Command pythonw).Source
$script  = "E:\tools\trae-auto-checkin\checkin.py"

$action  = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`""
$trigger = New-ScheduledTaskTrigger -Daily -At "09:05"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable

Register-ScheduledTask `
    -TaskName "TraeDailyCheckin" `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings
```

`pythonw.exe` 是无控制台版本，运行时不会弹出黑框。

## 命令行参数

| 参数 | 说明 |
|---|---|
| `--verify` | 只解密并查询签到状态，不领取（安全验证） |
| `--no-usage` | 不查询积分余额，只处理签到 |

## 日志

日志追加写入脚本同目录的 `checkin.log`：

```text
[2026-12-08 15:48:38] TOKEN_OK device=True uid=True
[2026-12-08 15:48:38] ALREADY_CHECKED credits=100 extra=100
[2026-12-08 15:48:38] BALANCE=xxx
```

常见状态：

| 状态 | 含义 |
|---|---|
| `CHECKIN_SUCCESS` | 今日签到领取成功 |
| `ALREADY_CHECKED` | 今日已签到，跳过 |
| `LOGIN_EXPIRED` | 登录态失效，需要打开客户端重新登录 |
| `CLAIM_FAIL` | 领取失败，日志含服务端错误码 |
| `USAGE_FAIL` | 余额查询失败，不影响签到结果 |

## 登录态失效怎么办？

TRAE 的 token 通常有有效期（约 14 天，以平台实际为准）。失效后脚本会记录：

```text
LOGIN_EXPIRED HTTP 401，登录态可能已失效
```

处理方式：

1. 打开 TRAE 桌面客户端；
2. 使用原账号重新登录；
3. 重新运行 `python checkin.py --verify` 验证；
4. 定时任务会自动读取新的登录态，无需改代码。

**不要手动复制、修改或上传 `storage.json` 和 `TinyStorage`。**

## 安全说明

- 脚本只读取以下两个本地文件，不修改、不上传：
  - `%APPDATA%\Trae CN\User\globalStorage\storage.json`
  - `%APPDATA%\Trae CN\aha\TinyStorage`
- 日志只记录布尔状态，不打印 token、用户 ID 或设备号。
- `.gitignore` 已排除 `*.log`、`user_data/`、`storage.json`、`TinyStorage` 等敏感文件。
- 本项目不包含任何真实账号数据、token、手机号或设备号。

## 合规与风险声明

本项目仅供本人账号使用，用于替代手动点击「每日签到」这一操作。

- ❌ 不用于批量账号、不用于刷量、不用于代理他人、不用于规避风控；
- ❌ 不破解、不伪造平台签名，不尝试越权访问任何数据；
- ❌ 不提供代刷、出售积分或其他商业服务。

**技术可行不等于规则允许。** 自动化访问可能违反平台用户协议，平台可能视情况采取积分作废、限制活动或封号等措施。使用者应自行阅读并遵守平台最新条款；如平台明确禁止自动化，请停止使用本项目。

## 免责声明

本项目按「现状」提供，不保证接口永久可用。TRAE 客户端升级后接口契约、加密格式或风控策略可能变化，导致脚本失效。使用本项目产生的一切后果由使用者自行承担。

## License

MIT
