# amazon-connect-voice-outbound

### Automatic Outbound with custom message

#### voice_outbound_ivr.py
<img width="763" height="445" alt="Image" src="https://github.com/user-attachments/assets/7316f6b4-3692-414d-a2dc-bc04c8e0dc53" />

#### voice_outbound_ivr_flow.json
<img width="1523" height="660" alt="Image" src="https://github.com/user-attachments/assets/d7b0a35e-bb64-4d32-b5de-47ef15ad18b9" />

> 截图为旧版本。当前联系流增加了：按键超时 8 秒并重播一次、按 2 后的二级菜单（延期还款 / 转人工）、转人工失败提示，并把客户选择写入联系属性。

---

### 联系流 `voice_outbound_ivr_flow.json`

导入方式：Connect 管理后台 → 路由 → 流 → 创建流 → 导入。导入后把“设置工作队列”块里的队列换成你自己实例的队列，然后发布。

#### 外呼时需要传入的联系属性

联系流会播报这些值，外呼时必须全部传入（Python / Go / CLI 的默认值相同）：

| 属性 | 默认值 | 说明 |
| --- | --- | --- |
| `UserName` | `康先生` | 客户称呼 |
| `LoanDate` | `2025年7月1日` | 贷款申请日期 |
| `LoanAmount` | `50000` | 贷款总金额（元） |
| `DueDate` | `8月1日` | 逾期的还款日 |
| `DueAmount` | `4478.67` | 还款金额（元） |
| `MinAmount` | `447.87` | 最低还款金额（元） |
| `Deadline` | `今天晚上8点` | 还款截止时间 |
| `Hotline` | `8778422670` | 回拨热线号码（逐位播报） |

#### 联系流写回的联系属性

可以在联系人搜索或联系记录（CTR）里查看，用于统计外呼结果：

| 属性 | 取值 |
| --- | --- |
| `repay_intent` | `will_pay`（按 1）、`cannot_pay`（按 2）、`no_response`（两次未按键或按错） |
| `followup` | 仅 `repay_intent=cannot_pay` 时写入：`extension`（申请延期）、`agent`（转人工）、`no_response` |

---

### 公共配置

Python、Go 两个版本都从环境变量读取实例和号码配置（Python 版也可以在页面的“配置项”里修改）：

```bash
export CONNECT_INSTANCE_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
export CONTACT_FLOW_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
export SOURCE_PHONE_NUMBER=+12065550199   # 可选，实例中已认领的号码
export AWS_REGION=us-east-1
```

电话号码必须是 E.164 格式（`+` 国家码 + 号码），例如 `+12065550100`、`+8613800138000`。

调用方需具备 `connect:StartOutboundVoiceContact` 权限。

### Python：`voice_outbound_ivr.py`

```bash
pip install streamlit boto3
streamlit run voice_outbound_ivr.py
```

账单信息在页面的“账单信息”折叠项中修改。每次提交都会带一个新的 `ClientToken`，避免重复外呼。

---

### Go CLI: `go/main.go`

使用 [AWS SDK for Go v2](https://pkg.go.dev/github.com/aws/aws-sdk-go-v2/service/connect#Client.StartOutboundVoiceContact)
的 `connect.Client.StartOutboundVoiceContact` 发起外呼，参数与 `voice_outbound_ivr.py` 保持一致。

#### 目录结构

```
ivr/
└── go/
    ├── go.mod
    └── main.go
```

#### 准备依赖

首次使用需在 `ivr/go/` 目录下拉取依赖：

```bash
cd ivr/go
go mod tidy
```

`go mod tidy` 会自动添加以下模块：

- `github.com/aws/aws-sdk-go-v2`
- `github.com/aws/aws-sdk-go-v2/config`
- `github.com/aws/aws-sdk-go-v2/service/connect`

#### 配置 AWS 凭证

程序使用默认凭证链（环境变量、`~/.aws/config`、IAM Role 等），例如 `aws configure` 或 `aws sso login`。

#### 运行

```bash
go run . \
  -phone-number=+12065550100 \
  -user-name=康先生 \
  -instance-id=$CONNECT_INSTANCE_ID \
  -contact-flow-id=$CONTACT_FLOW_ID \
  -source-phone-number=$SOURCE_PHONE_NUMBER \
  -region=us-east-1
```

已设置上面的环境变量时，只需传目标号码：

```bash
go build -o voice-outbound .
./voice-outbound -phone-number=+12065550100 -due-amount=3000 -deadline=明天中午12点
```

#### 命令行参数

| 标志 | 默认值 | 说明 | 对应 API 字段 |
| --- | --- | --- | --- |
| `-phone-number` | _(必填)_ | 目标号码 (E.164) | `DestinationPhoneNumber` |
| `-user-name` | `康先生` | 用户姓名 | `Attributes.UserName` |
| `-instance-id` | `$CONNECT_INSTANCE_ID` | Amazon Connect 实例 ID | `InstanceId` |
| `-contact-flow-id` | `$CONTACT_FLOW_ID` | 联系流 ID | `ContactFlowId` |
| `-source-phone-number` | `$SOURCE_PHONE_NUMBER` | 主叫号码（留空则不传） | `SourcePhoneNumber` |
| `-client-token` | _(自动生成)_ | 幂等令牌，重试时传同一个值不会重复外呼 | `ClientToken` |
| `-loan-date` / `-loan-amount` / `-due-date` / `-due-amount` / `-min-amount` / `-deadline` / `-hotline` | 见上方属性表 | 账单信息 | `Attributes.LoanDate` 等 |
| `-region` | _(空)_ | AWS 区域，留空则使用默认配置 | — |

#### 输出示例

```
成功发起外呼电话到 +12065550100, ContactId: 12345678-aaaa-bbbb-cccc-1234567890ab
```

---

### AWS CLI: `aws connect start-outbound-voice-contact`

直接通过 [AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/connect/start-outbound-voice-contact.html)
发起外呼，参数取值与 `voice_outbound_ivr.py` 保持一致。

#### 前置条件

- 已安装 [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)。
- 已配置具备 `connect:StartOutboundVoiceContact` 权限的凭证。
- 已设置上面“公共配置”中的环境变量。

#### 命令示例

```bash
aws connect start-outbound-voice-contact \
  --region us-east-1 \
  --destination-phone-number "+12065550100" \
  --contact-flow-id "$CONTACT_FLOW_ID" \
  --instance-id "$CONNECT_INSTANCE_ID" \
  --source-phone-number "$SOURCE_PHONE_NUMBER" \
  --client-token "$(uuidgen)" \
  --attributes '{"UserName":"康先生","LoanDate":"2025年7月1日","LoanAmount":"50000","DueDate":"8月1日","DueAmount":"4478.67","MinAmount":"447.87","Deadline":"今天晚上8点","Hotline":"8778422670"}'
```

> 提示：`--client-token` 保证调用幂等。重试同一次外呼时传入相同的值，Connect 不会重复拨号。

#### 参数说明

| CLI 参数 | 取值 | 对应 API 字段 |
| --- | --- | --- |
| `--destination-phone-number` | `+12065550100` | `DestinationPhoneNumber` |
| `--contact-flow-id` | `$CONTACT_FLOW_ID` | `ContactFlowId` |
| `--instance-id` | `$CONNECT_INSTANCE_ID` | `InstanceId` |
| `--source-phone-number` | `$SOURCE_PHONE_NUMBER` | `SourcePhoneNumber` |
| `--client-token` | `$(uuidgen)` | `ClientToken` |
| `--attributes` | 见上方属性表 | `Attributes` |
| `--region` | `us-east-1` | — |

#### 返回示例

```json
{
    "ContactId": "12345678-aaaa-bbbb-cccc-1234567890ab"
}
```
