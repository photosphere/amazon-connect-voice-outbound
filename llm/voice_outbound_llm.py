import os
import re
import time
import uuid

import streamlit as st
import boto3

# 初始化页面配置
st.set_page_config(page_title="语音外呼Demo", page_icon="📞")

# 设置页面标题
st.title("语音外呼Demo")

# E.164 号码格式：+ 国家码 + 号码，共 8~16 个字符
E164_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")

# 会话记录保留时间（DynamoDB TTL）
SESSION_TTL_SECONDS = 24 * 3600

DEFAULT_PROMPT = (
    '你是一个信用卡还款提醒中心的AI助手，正在进行外呼服务。请按照以下流程与客户进行对话：确认客户身份（仅需确认是否为持卡人'
    '本人，无需获取敏感个人信息），告知本次通话的目的是提醒信用卡还款核心流程 还款意愿询问 礼貌提醒客户信用卡有一笔金额50'
    '00元2025年8月4日即将到期的账单，询问客户是否能够按时完成还款，处理客户回应。如客户表示能按时还款：表示感谢，提醒'
    '还款日期，简要说明还款渠道。如客户表示无法按时还款，表示理解并询问是否遇到还款困难，清晰提供三个选项：申请延后还款、转人'
    '工客服处理、或其他帮助。延后还款处理：如客户选择申请延后还款，询问客户需要延后的具体时间（几天或几周），根据客户回答提供'
    '相应的延期方案，说明延期可能产生的影响（如额外费用、记录等）对话指南。 保持语气专业、友善且有耐心 不对客户的还款能力做'
    '评判，尊重客户隐私，不过度询问财务困难的具体原因。避免使用威胁性或过于强硬的语言，提供清晰的选项和建议，整个交流过程中保'
    '持尊重和理解。结束语：感谢客户的时间和配合，最后询问客户是否还有其他问题。 礼貌道别请根据以上指引，与客户进行信用卡还款'
    '催收的对话，注意根据客户的不同回应灵活调整交流策略。每次回答的字数控制在150字以内，确保信息清晰易懂。不要回答跟信用卡'
    '还款不相关的问题。不要给初跟信用卡还款不相关的建议。'
)


# 保存本通电话的提示词，Lambda 按 SessionKey 读取，并在同一条记录里累积对话历史
def save_call_session(table_name, session_key, prompt_content, user_name):
    table = boto3.resource('dynamodb').Table(table_name)
    table.put_item(Item={
        'SessionKey': session_key,
        'Prompt': prompt_content,
        'UserName': user_name,
        'History': [],
        'ExpiresAt': int(time.time()) + SESSION_TTL_SECONDS,
    })


# 外呼语音通话函数
def start_outbound_voice_call(
    phone_number,
    user_name,
    connect_instance_id,
    contact_flow_id,
    session_key,
    source_phone_number=None
):
    try:
        # 初始化 Amazon Connect 客户端
        connect_client = boto3.client('connect')

        # SessionKey 由联系流传给 Lex 会话属性，Lambda 用它找到本通电话的提示词和历史
        attributes = {'UserName': user_name, 'SessionKey': session_key}

        # 准备 API 调用参数（ClientToken 保证同一次提交不会重复外呼）
        params = {
            'DestinationPhoneNumber': phone_number,
            'ContactFlowId': contact_flow_id,
            'InstanceId': connect_instance_id,
            'Attributes': attributes,
            'ClientToken': session_key,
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

    # 提示词输入（每通电话单独保存，不同通话可以使用不同提示词）
    prompt_content = st.text_area("请输入提示词",
                                  placeholder="请输入您的提示词内容...",
                                  height=330, value=DEFAULT_PROMPT, max_chars=8000)

    # 配置项折叠（默认值来自环境变量）
    with st.expander("配置项", expanded=False):
        connect_instance_id = st.text_input("Connect实例ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                                            value=os.environ.get("CONNECT_INSTANCE_ID", ""))
        contact_flow_id = st.text_input("联系流ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                                        value=os.environ.get("CONTACT_FLOW_ID", ""))
        source_phone_number = st.text_input("源电话号码（可选）", placeholder="+12065550199",
                                            value=os.environ.get("SOURCE_PHONE_NUMBER", ""))
        table_name = st.text_input("会话表名（DynamoDB）", placeholder="VoiceOutboundStack-SessionTable...",
                                   value=os.environ.get("SESSION_TABLE_NAME", ""))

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
        elif not prompt_content.strip():
            st.error("请输入提示词内容")
        elif not connect_instance_id:
            st.error("请输入Connect实例ID")
        elif not contact_flow_id:
            st.error("请输入联系流ID")
        elif not table_name:
            st.error("请输入会话表名")
        else:
            session_key = str(uuid.uuid4())
            try:
                # 先保存提示词；保存失败就不外呼，避免用错提示词
                save_call_session(table_name, session_key, prompt_content.strip(), user_name.strip())
            except Exception as e:
                st.error(f"保存提示词失败，未发起外呼: {str(e)}")
            else:
                try:
                    response = start_outbound_voice_call(
                        phone_number=phone_number,
                        user_name=user_name.strip(),
                        connect_instance_id=connect_instance_id,
                        contact_flow_id=contact_flow_id,
                        session_key=session_key,
                        source_phone_number=source_phone_number or None
                    )
                    st.success(f"外呼成功！ContactId: {response['ContactId']}")
                except Exception as e:
                    st.error(f"外呼失败: {str(e)}")
