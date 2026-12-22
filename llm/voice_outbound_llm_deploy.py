import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Amazon Connect自动化部署", page_icon="🚀")
st.title("Amazon Connect自动化部署")

HERE = Path(__file__).resolve().parent
CDK_APP = HERE / "cdk_app.py"
REQUIRED_FILES = ["cdk_app.py", "lambda/lambda_function.py",
                  "voice_outbound_llm_flow.json", "voice_outbound_llm_lex.zip"]
DEFAULT_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


def cdk_command():
    """Use a globally installed cdk CLI, otherwise run it through npx."""
    if shutil.which("cdk"):
        return ["cdk"]
    return ["npx", "--yes", "aws-cdk@2"]


def deploy_resources(aws_access_key, aws_secret_key, region, connect_instance_id,
                     queue_id, model_id, stack_name, use_default_credentials=False):
    """部署AWS资源，返回 (是否成功, 标准输出, 错误输出)"""
    # 凭证只传给子进程，不写入当前 Streamlit 进程的环境变量
    env = dict(os.environ, AWS_REGION=region, AWS_DEFAULT_REGION=region)
    if not use_default_credentials:
        env.update(AWS_ACCESS_KEY_ID=aws_access_key, AWS_SECRET_ACCESS_KEY=aws_secret_key)
        env.pop("AWS_SESSION_TOKEN", None)
        env.pop("AWS_PROFILE", None)

    try:
        # 在当前 Python 环境安装 CDK 依赖
        subprocess.run([sys.executable, "-m", "pip", "install", "-q",
                        "aws-cdk-lib>=2.150.0", "constructs>=10.0.0"],
                       check=True, capture_output=True, text=True, env=env)

        with tempfile.TemporaryDirectory() as out_dir:
            common = ["--app", f'"{sys.executable}" "{CDK_APP}"', "--output", out_dir,
                      "-c", f"instance_id={connect_instance_id}",
                      "-c", f"queue_id={queue_id}",
                      "-c", f"model_id={model_id}",
                      "-c", f"stack_name={stack_name}"]

            # Bootstrap CDK环境（已 bootstrap 的账号/区域会直接跳过）
            bootstrap = subprocess.run(cdk_command() + ["bootstrap"] + common,
                                       cwd=HERE, capture_output=True, text=True, env=env)
            if bootstrap.returncode != 0:
                return False, bootstrap.stdout, f"Bootstrap失败: {bootstrap.stderr}"

            # 部署
            result = subprocess.run(cdk_command() + ["deploy", stack_name, "--require-approval", "never"] + common,
                                    cwd=HERE, capture_output=True, text=True, env=env)
            return result.returncode == 0, result.stdout, result.stderr

    except subprocess.CalledProcessError as e:
        return False, e.stdout or "", e.stderr or str(e)
    except Exception as e:
        return False, "", str(e)


# Streamlit界面
with st.form("deploy_form"):
    st.subheader("AWS配置")
    use_default_credentials = st.checkbox("使用默认AWS凭证", value=True,
                                          help="使用本地配置的AWS凭证（环境变量、~/.aws/config 等）")

    if not use_default_credentials:
        aws_access_key = st.text_input("AWS Access Key ID", type="password")
        aws_secret_key = st.text_input("AWS Secret Access Key", type="password")
    else:
        aws_access_key = ""
        aws_secret_key = ""

    region = st.selectbox("AWS Region", ["us-east-1", "us-west-2", "eu-west-2", "eu-central-1",
                                         "ap-southeast-1", "ap-southeast-2", "ap-northeast-1"])

    st.subheader("Amazon Connect配置")
    connect_instance_id = st.text_input("Amazon Connect实例ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx")
    queue_id = st.text_input("转人工使用的队列ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                             help="Connect 管理后台 → 路由 → 队列，打开队列后 URL 中的 ID")
    model_id = st.text_input("Bedrock 模型ID", value=DEFAULT_MODEL_ID)
    stack_name = st.text_input("Stack名称", value="VoiceOutboundStack", placeholder="输入CDK Stack名称")

    if st.form_submit_button("开始部署"):
        required_fields = [connect_instance_id, queue_id, model_id, stack_name]
        if not use_default_credentials:
            required_fields += [aws_access_key, aws_secret_key]

        if not all(required_fields):
            st.error("请填写所有必填字段")
        else:
            with st.spinner("正在部署资源..."):
                success, stdout, stderr = deploy_resources(
                    aws_access_key, aws_secret_key, region, connect_instance_id,
                    queue_id, model_id, stack_name, use_default_credentials)

                if success:
                    st.success("部署成功！把输出中的 ContactFlowId 和 SessionTableName 填到 voice_outbound_llm.py 的配置项里。")
                    # cdk deploy 把 Outputs 打印在 stderr
                    st.text_area("部署输出", (stdout or "") + (stderr or ""), height=300)
                else:
                    st.error("部署失败")
                    st.text_area("错误信息", (stderr or "") + (stdout or ""), height=300)

# 文件检查状态
st.subheader("部署文件状态")
for file_name in REQUIRED_FILES:
    if (HERE / file_name).exists():
        st.success(f"✅ {file_name}")
    else:
        st.error(f"❌ {file_name} - 文件不存在")
