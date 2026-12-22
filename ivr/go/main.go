// Command voice_outbound_ivr 通过 AWS SDK for Go v2 调用 Amazon Connect 的
// StartOutboundVoiceContact API 发起一通外呼电话。
//
// 参考文档:
//
//	https://pkg.go.dev/github.com/aws/aws-sdk-go-v2/service/connect#Client.StartOutboundVoiceContact
//
// 参数与同目录上一级的 voice_outbound_ivr.py 保持一致。实例 ID、联系流 ID 和
// 主叫号码的默认值来自环境变量 CONNECT_INSTANCE_ID / CONTACT_FLOW_ID /
// SOURCE_PHONE_NUMBER，可通过命令行标志覆盖。
package main

import (
	"context"
	"crypto/rand"
	"flag"
	"fmt"
	"log"
	"os"
	"regexp"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/connect"
)

// E.164 号码格式：+ 国家码 + 号码，共 8~16 个字符
var e164 = regexp.MustCompile(`^\+[1-9]\d{6,14}$`)

// billField 对应联系流 voice_outbound_ivr_flow.json 中的 $.Attributes.<Attr>
type billField struct {
	Attr, Flag, Default, Usage string
}

var billFields = []billField{
	{"LoanDate", "loan-date", "2025年7月1日", "贷款申请日期"},
	{"LoanAmount", "loan-amount", "50000", "贷款总金额（元）"},
	{"DueDate", "due-date", "8月1日", "逾期的还款日"},
	{"DueAmount", "due-amount", "4478.67", "还款金额（元）"},
	{"MinAmount", "min-amount", "447.87", "最低还款金额（元）"},
	{"Deadline", "deadline", "今天晚上8点", "还款截止时间"},
	{"Hotline", "hotline", "8778422670", "回拨热线号码"},
}

// newClientToken 生成 UUID v4，作为 ClientToken 保证重试不会重复外呼。
func newClientToken() string {
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		log.Fatalf("生成 ClientToken 失败: %v", err)
	}
	b[6] = (b[6] & 0x0f) | 0x40
	b[8] = (b[8] & 0x3f) | 0x80
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[0:4], b[4:6], b[6:8], b[8:10], b[10:16])
}

func main() {
	var (
		phoneNumber       string
		userName          string
		instanceID        string
		contactFlowID     string
		sourcePhoneNumber string
		region            string
		clientToken       string
	)

	flag.StringVar(&phoneNumber, "phone-number", "", "目标电话号码 (E.164 格式, 必填), 对应 DestinationPhoneNumber")
	flag.StringVar(&userName, "user-name", "康先生", "用户名称, 作为 Attributes.UserName 传入联系流")
	flag.StringVar(&instanceID, "instance-id", os.Getenv("CONNECT_INSTANCE_ID"), "Amazon Connect 实例 ID, 对应 InstanceId (默认取 $CONNECT_INSTANCE_ID)")
	flag.StringVar(&contactFlowID, "contact-flow-id", os.Getenv("CONTACT_FLOW_ID"), "联系流 ID, 对应 ContactFlowId (默认取 $CONTACT_FLOW_ID)")
	flag.StringVar(&sourcePhoneNumber, "source-phone-number", os.Getenv("SOURCE_PHONE_NUMBER"), "主叫号码 (可选, 留空则不传), 对应 SourcePhoneNumber (默认取 $SOURCE_PHONE_NUMBER)")
	flag.StringVar(&region, "region", "", "AWS 区域 (留空则使用环境变量或默认配置)")
	flag.StringVar(&clientToken, "client-token", "", "幂等令牌 (留空则自动生成), 对应 ClientToken")

	billValues := make([]*string, len(billFields))
	for i, f := range billFields {
		billValues[i] = flag.String(f.Flag, f.Default, f.Usage+", 对应 Attributes."+f.Attr)
	}
	flag.Parse()

	if phoneNumber == "" || instanceID == "" || contactFlowID == "" {
		log.Println("phone-number, instance-id, contact-flow-id 均为必填")
		flag.Usage()
		os.Exit(2)
	}
	if !e164.MatchString(phoneNumber) {
		log.Fatalf("phone-number 不是有效的 E.164 号码: %q", phoneNumber)
	}
	if sourcePhoneNumber != "" && !e164.MatchString(sourcePhoneNumber) {
		log.Fatalf("source-phone-number 不是有效的 E.164 号码: %q", sourcePhoneNumber)
	}

	attributes := map[string]string{"UserName": userName}
	for i, f := range billFields {
		if *billValues[i] == "" {
			log.Fatalf("-%s 不能为空 (联系流会播报这个值)", f.Flag)
		}
		attributes[f.Attr] = *billValues[i]
	}
	if clientToken == "" {
		clientToken = newClientToken()
	}

	ctx := context.Background()

	// 加载默认 AWS 配置 (环境变量, ~/.aws/credentials, ~/.aws/config 等).
	loadOpts := []func(*config.LoadOptions) error{}
	if region != "" {
		loadOpts = append(loadOpts, config.WithRegion(region))
	}
	cfg, err := config.LoadDefaultConfig(ctx, loadOpts...)
	if err != nil {
		log.Fatalf("加载 AWS 配置失败: %v", err)
	}

	client := connect.NewFromConfig(cfg)

	input := &connect.StartOutboundVoiceContactInput{
		DestinationPhoneNumber: aws.String(phoneNumber),
		ContactFlowId:          aws.String(contactFlowID),
		InstanceId:             aws.String(instanceID),
		Attributes:             attributes,
		ClientToken:            aws.String(clientToken),
	}

	if sourcePhoneNumber != "" {
		input.SourcePhoneNumber = aws.String(sourcePhoneNumber)
	}

	resp, err := client.StartOutboundVoiceContact(ctx, input)
	if err != nil {
		log.Fatalf("外呼失败: %v", err)
	}

	fmt.Printf("成功发起外呼电话到 %s, ContactId: %s\n", phoneNumber, aws.ToString(resp.ContactId))
}
