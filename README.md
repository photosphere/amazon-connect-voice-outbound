# amazon-connect-voice-outbound

### Use Case 1 - Automatic Outbound with custom message
按键式（DTMF）催收提醒。代码、联系流和 Go / CLI 用法见 [ivr/README.md](ivr/README.md)。

#### voice_outbound_ivr.py
<img width="763" height="445" alt="Image" src="https://github.com/user-attachments/assets/7316f6b4-3692-414d-a2dc-bc04c8e0dc53" />
#### voice_outbound_ivr_flow.json
<img width="1523" height="660" alt="Image" src="https://github.com/user-attachments/assets/d7b0a35e-bb64-4d32-b5de-47ef15ad18b9" />

### Use Case 2 - Automatic Outbound with GenAI prompt
#### voice_outbound_llm.py
<img width="738" height="782" alt="Image" src="https://github.com/user-attachments/assets/3579e917-5028-47c8-9e64-9c75d20e2e2a" />

#### 工作方式

```
voice_outbound_llm.py ──① 写入提示词──▶ DynamoDB（SessionKey）
        │                                   ▲
        └──② StartOutboundVoiceContact      │ ④ 读提示词 + 对话历史，写回本轮
             (UserName, SessionKey)         │
                     ▼                      │
           联系流 ──③ Lex V2 (zh_CN) ──▶ Lambda ──▶ Bedrock Converse
                     ▲                      │
                     └── ⑤ next_action ─────┘   transfer → 转人工队列
                                                end      → 挂断
```

1. 页面为每通电话生成一个 `SessionKey`，把提示词和客户称呼写入 DynamoDB。不同通话可以同时使用不同的提示词。
2. 发起外呼，联系属性带上 `UserName` 和 `SessionKey`。
3. 联系流播报“您好，请问您是 XX 吗？”，然后进入 Lex。Lex 没有匹配到“转人工 / 结束”意图的话都交给 Lambda（FallbackIntent）。
4. Lambda 读取本通电话的提示词和完整对话历史，调用 Bedrock，并把本轮问答写回 DynamoDB。
5. 模型需要转人工或结束通话时会在回复末尾加 `[TRANSFER]` / `[END]`。Lambda 去掉标记后，把动作放进 Lex 会话属性 `next_action`，联系流据此转接或挂断。

客户连续不说话时，联系流会追问“您好，请问您还在听吗？”，累计 2 次后播报结束语并挂断。

#### 部署：`voice_outbound_llm_deploy.py`

```bash
pip install streamlit boto3
streamlit run llm/voice_outbound_llm_deploy.py
```

填写区域、Connect 实例 ID、转人工用的队列 ID 和 Bedrock 模型 ID 后点“开始部署”。页面通过 CDK（`llm/cdk_app.py`）创建：

- DynamoDB 会话表（TTL 24 小时）
- Lambda（`llm/lambda/lambda_function.py`，Python 3.13）。权限只有这张表的读写和指定模型的 `bedrock:InvokeModel`
- Lex V2 机器人（从 `voice_outbound_llm_lex.zip` 导入）、版本、`live` 别名，并关联到 Connect 实例
- 联系流（`voice_outbound_llm_flow.json`，Lex 别名和队列替换为新建的资源）

需要本机有 Node.js（自动用 `npx aws-cdk@2`，或使用已安装的 `cdk`）。部署输出中的 `ContactFlowId` 和 `SessionTableName` 就是外呼页面需要的配置。

默认模型为 `us.anthropic.claude-haiku-4-5-20251001-v1:0`（跨区域推理配置文件）。原来使用的 `anthropic.claude-3-haiku-20240307-v1:0` 已经停止服务，调用会返回 `ResourceNotFoundException`。

#### 外呼：`voice_outbound_llm.py`

```bash
export CONNECT_INSTANCE_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
export CONTACT_FLOW_ID=<部署输出的 ContactFlowId>
export SESSION_TABLE_NAME=<部署输出的 SessionTableName>
export SOURCE_PHONE_NUMBER=+12065550199   # 可选
export AWS_REGION=us-east-1
streamlit run llm/voice_outbound_llm.py
```

调用方需要 `connect:StartOutboundVoiceContact` 和这张表的 `dynamodb:PutItem` 权限。

#### 手动部署（不用 CDK）

1. 在 Lex V2 控制台导入 `voice_outbound_llm_lex.zip`，构建 `zh_CN`，创建版本和别名。在别名的 `zh_CN` 语言设置里指定 Lambda。
2. 创建 Lambda（Python 3.13），上传 `voice_outbound_llm_lambda.zip`，设置环境变量 `TABLE_NAME` 和 `MODEL_ID`。超时设为 30 秒。给执行角色授予表的读写和 `bedrock:InvokeModel` 权限。
3. 创建 DynamoDB 表：分区键 `SessionKey`（String），TTL 属性 `ExpiresAt`。
4. 在 Connect 实例的“流”设置里添加 Lex 机器人别名。导入 `voice_outbound_llm_flow.json`，把 Lex 块的别名和“设置工作队列”块的队列换成自己的，然后发布。

Lambda 环境变量：

| 变量 | 说明 |
| --- | --- |
| `TABLE_NAME` | 会话表名。不设置时没有对话记忆，提示词取下面的兜底值 |
| `MODEL_ID` | Bedrock 模型或推理配置文件 ID |
| `MAX_TOKENS` | 单轮回复上限，默认 300 |
| `MAX_HISTORY_TURNS` | 带给模型的历史轮数，默认 20 |
| `UseExternalPrompt` | 可选，`s3://bucket/key` 形式的兜底提示词（需要 `s3:GetObject` 权限） |
| `Prompt` | 可选，兜底提示词文本 |

### Use Case 3 - Automatic Outbound with Lex bot / voicemail detection
见 [lex/README.md](lex/README.md)。
