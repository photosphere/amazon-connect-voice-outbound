# amazon-connect-voice-outbound

### Automatic Outbound with Lex bot

这个目录有两个场景，各自对应一个 Streamlit 外呼页面和一个联系流。

| 页面 | 联系流 | 场景 |
| --- | --- | --- |
| `voice_outbound_lex.py` | `voice_outbound_lex_flow.json` | 催收提醒，客户用语音回答（Lex 识别“可以还款 / 申请延期 / 转人工”） |
| `voice_outbound_lex_voicemail.py` | `voice_outbound_lex_voicemail_flow.json` | 外呼后用 Lex 判断接听方是真人还是语音信箱，结果写入联系属性 `amd_result` |

两个联系流引用的 Lex 机器人别名和队列都属于原作者的演示账号。导入到自己的实例后，需要在 Lex 块和“设置工作队列”块里换成你自己的机器人和队列，然后发布。

---

### 公共配置

两个页面都从环境变量读取默认配置，也可以在页面的“配置项”里修改：

```bash
export CONNECT_INSTANCE_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
export CONTACT_FLOW_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
export SOURCE_PHONE_NUMBER=+12065550199   # 可选，实例中已认领的号码
export AWS_REGION=us-east-1

pip install streamlit boto3 pandas
```

电话号码必须是 E.164 格式（`+` 国家码 + 号码），例如 `+12065550100`、`+525500000000`。每次提交都会带一个新的 `ClientToken`，避免重复外呼。

---

### 催收提醒：`voice_outbound_lex.py`

```bash
streamlit run voice_outbound_lex.py
```

外呼时传入 `UserName`（客户称呼）和 `Language`。联系流先问“请问是 XX 吗?”，再根据 Lex 返回的意图分支：

- `CustomerIntent` 且槽位 `DebtResult=可以`：确认还款时间后挂断。
- `DelayIntent`：告知客服专员会联系处理延期，然后挂断。
- `TransferToAgentIntent`：转人工队列。

调用方需具备 `connect:StartOutboundVoiceContact` 权限。

---

### 语音信箱检测：`voice_outbound_lex_voicemail.py`

```bash
streamlit run voice_outbound_lex_voicemail.py
```

联系流接通后用一个只含 `VoicemailIntent` 的 Lex 机器人听接听方的第一句话，并写入联系属性：

| `amd_result` | 含义 |
| --- | --- |
| `voicemail` | 命中 `VoicemailIntent`（语音信箱提示音或问候语） |
| `human` | 未命中，按真人处理 |
| `error` | Lex 调用出错 |

页面按钮：

- **外呼**：发起外呼，记录 `ContactId` 和发起时间。
- **更新**：调用 `DescribeContact`，显示接通、转坐席、挂断时间、挂断原因和 `amd_result`。
- **导出**：把当前表格导出为 CSV。
- **加载通话**：显示 `DescribeContact` 的完整返回。

调用方需具备 `connect:StartOutboundVoiceContact` 和 `connect:DescribeContact` 权限。
