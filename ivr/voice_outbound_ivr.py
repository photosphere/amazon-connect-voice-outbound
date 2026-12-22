import os
import re
import uuid

import streamlit as st
import boto3

# 初始化页面配置
st.set_page_config(page_title="语音外呼Demo", page_icon="📞")

# 设置页面标题
st.title("语音外呼Demo")

# E.164 号码格式：+ 国家码 + 号码，共 8~16 个字符
E164_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")

# 联系流 voice_outbound_ivr_flow.json 播报的账单信息（$.Attributes.xxx）
BILL_FIELDS = [
    ("LoanDate", "贷款申请日期", "2025年7月1日"),
    ("LoanAmount", "贷款总金额（元）", "50000"),
    ("DueDate", "逾期的还款日", "8月1日"),
    ("DueAmount", "还款金额（元）", "4478.67"),
    ("MinAmount", "最低还款金额（元）", "447.87"),
    ("Deadline", "还款截止时间", "今天晚上8点"),
    ("Hotline", "回拨热线号码", "8778422670"),
]


# 外呼语音通话函数
def start_outbound_voice_call(
    phone_number,
    user_name,
    connect_instance_id,
    contact_flow_id,
    bill_attributes,
    source_phone_number=None
):
    try:
        # 初始化 Amazon Connect 客户端
        connect_client = boto3.client('connect')

        # 准备联系属性
        attributes = {'UserName': user_name, **bill_attributes}

        # 准备 API 调用参数（ClientToken 保证同一次提交不会重复外呼）
        params = {
            'DestinationPhoneNumber': phone_number,
            'ContactFlowId': contact_flow_id,
            'InstanceId': connect_instance_id,
            'Attributes': attributes,
            'ClientToken': str(uuid.uuid4()),
        }

        # 添加可选参数（如果提供）
        if source_phone_number:
            params['SourcePhoneNumber'] = source_phone_number

        # 发起外呼电话
        response = connect_client.start_outbound_voice_contact(**params)

        print(f"成功发起外呼电话到 {phone_number}，ContactId: {response['ContactId']}")
        return response

    except Exception as e:
        print(f"发生未预期的错误: {str(e)}")
        raise


# 创建表单
with st.form("outbound_form"):
    # 用户名称输入
    user_name = st.text_input("请输入用户名称",
                              value="康先生",
                              max_chars=50)

    # 手机号码输入
    phone_number = st.text_input("请输入手机号码（E.164 格式）",
                                 placeholder="+12065550100",
                                 max_chars=16)

    # 账单信息折叠
    with st.expander("账单信息", expanded=False):
        bill_attributes = {
            key: st.text_input(label, value=default)
            for key, label, default in BILL_FIELDS
        }

    # 配置项折叠（默认值来自环境变量）
    with st.expander("配置项", expanded=False):
        connect_instance_id = st.text_input("Connect实例ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                                            value=os.environ.get("CONNECT_INSTANCE_ID", ""))
        contact_flow_id = st.text_input("联系流ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                                        value=os.environ.get("CONTACT_FLOW_ID", ""))
        source_phone_number = st.text_input("源电话号码（可选）", placeholder="+12065550199",
                                            value=os.environ.get("SOURCE_PHONE_NUMBER", ""))

    # 外呼按钮
    if st.form_submit_button("外呼"):
        phone_number = phone_number.strip()
        source_phone_number = source_phone_number.strip()
        if not user_name.strip():
            st.error("请输入用户名称")
        elif not E164_PATTERN.match(phone_number):
            st.error("请输入有效的手机号码（E.164 格式，例如 +8613800138000）")
        elif source_phone_number and not E164_PATTERN.match(source_phone_number):
            st.error("源电话号码不是有效的 E.164 格式")
        elif not all(v.strip() for v in bill_attributes.values()):
            st.error("请填写完整的账单信息")
        elif not connect_instance_id:
            st.error("请输入Connect实例ID")
        elif not contact_flow_id:
            st.error("请输入联系流ID")
        else:
            try:
                response = start_outbound_voice_call(
                    phone_number=phone_number,
                    user_name=user_name,
                    connect_instance_id=connect_instance_id,
                    contact_flow_id=contact_flow_id,
                    bill_attributes={k: v.strip() for k, v in bill_attributes.items()},
                    source_phone_number=source_phone_number or None
                )
                st.success(f"外呼成功！ContactId: {response['ContactId']}")
            except Exception as e:
                st.error(f"外呼失败: {str(e)}")
