"""
YouTube 金融视频分析器 (免费版)
- AI: Google Gemini API 免费额度 (直接读取 YouTube 链接)
- 行情: yfinance (免费)
运行: streamlit run app.py
"""
import json
import re
from datetime import datetime

import pandas as pd
import streamlit as st
import yfinance as yf
from google import genai
from google.genai import types

st.set_page_config(page_title="YouTube 金融视频分析器", page_icon="📈", layout="wide")


def _secret(name):
    try:
        return st.secrets.get(name)
    except Exception:
        return None


# 密码锁：在 Secrets 设置 APP_PASSWORD 后生效，防止别人用掉你的免费额度
_pw = _secret("APP_PASSWORD")
if _pw and not st.session_state.get("authed"):
    st.title("🔒 请输入密码")
    if st.text_input("密码", type="password") == _pw:
        st.session_state["authed"] = True
        st.rerun()
    st.stop()

# ----------------------------------------------------------------------------
# Prompt：报告专业程度主要取决于这里，可以按需要修改
# ----------------------------------------------------------------------------
SYSTEM_PROMPT = """你是一名严谨的买方研究分析师 (buy-side analyst)，负责审阅金融/市场类视频，
为投资委员会写一份客观、可核查的研究笔记。

原则：
1. 只根据视频内容写，不编造。听不清或不确定的内容标记【不确定】。
2. 严格区分三种内容：主讲人陈述的【事实】、主讲人的【观点/预测】、你自己的【分析师评估】。
3. 所有关键说法尽量附上视频时间戳 (mm:ss)。
4. 对主讲人的论证保持怀疑：指出逻辑漏洞、缺失的数据、幸存者偏差、过度自信等。
5. 留意利益冲突：赞助、带货、课程/社群引流、推荐码、自己持仓等。
6. 不给出个人投资建议，只做研究分析。
"""

REPORT_TEMPLATE = """请用{lang}输出一份 Markdown 研究报告，结构如下：

# 视频研究报告：<视频主题>

## 1. 一句话结论
## 2. 视频概况
频道/主讲人、视频类型（宏观/个股/技术分析/行业/加密货币等）、视频中透露的录制时间线索、目标观众。
## 3. 核心观点摘要
按重要性排序，每条附时间戳。
## 4. 涉及标的
表格：标的 | 市场 | 主讲人立场(看多/看空/中性) | 提到的价位/目标价 | 时间框架 | 主要论据 | 时间戳
## 5. 关键数据与说法核查清单
表格：说法 | 时间戳 | 类型(事实/观点/预测) | 是否可核查 | 建议核查来源
## 6. 论证质量评估
逻辑是否成立、证据强度、被忽略的反方观点/风险。给出 1–5 分评分并说明理由。
## 7. 利益冲突与偏见提示
## 8. 宏观与行业背景
视频观点放在什么样的市场环境下才成立。
## 9. 要点与后续研究问题
列出值得进一步研究的问题。{depth_note}

报告最后，另起一个 ```json 代码块，列出视频提到的可交易标的，格式：
{{"tickers": [{{"symbol": "NVDA", "name": "NVIDIA", "market": "US"}}]}}
symbol 必须是 Yahoo Finance 代码：马来西亚 Bursa 用数字代码加 .KL（如 Maybank = 1155.KL），
印尼加 .JK，香港加 .HK，新加坡加 .SI，美股直接用代码，指数如 ^GSPC，加密货币如 BTC-USD。
不确定的代码不要列出。没有标的就返回空数组。
"""

DEPTH_NOTES = {
    "标准": "",
    "深度": "\n\n深度模式：每个章节都要尽量详细，第 5 节至少列出 10 条说法（如果视频中有），"
            "第 6 节逐条拆解主讲人的主要论证链。",
}


# ----------------------------------------------------------------------------
# 工具函数
# ----------------------------------------------------------------------------
def extract_video_id(url: str):
    pattern = r"(?:v=|youtu\.be/|shorts/|live/|embed/)([A-Za-z0-9_-]{11})"
    m = re.search(pattern, url)
    return m.group(1) if m else None


def get_api_key():
    try:
        if "GEMINI_API_KEY" in st.secrets:
            return st.secrets["GEMINI_API_KEY"]
    except Exception:
        pass
    return None


@st.cache_data(ttl=3600, show_spinner=False)
def list_models(api_key: str):
    client = genai.Client(api_key=api_key)
    names = []
    for m in client.models.list():
        name = m.name.replace("models/", "")
        actions = getattr(m, "supported_actions", None) or []
        if "generateContent" in actions and "gemini" in name and not any(
            bad in name for bad in ("image", "tts", "embedding", "audio", "live")
        ):
            names.append(name)
    # 把 flash 放前面（免费额度最宽松）
    return sorted(set(names), key=lambda n: (("flash" not in n), "lite" in n, n), reverse=False)


def fetch_transcript(video_id: str):
    from youtube_transcript_api import YouTubeTranscriptApi

    fetched = YouTubeTranscriptApi().fetch(video_id, languages=["zh-Hans", "zh-Hant", "zh", "en", "ms", "id"])
    lines = []
    for s in fetched:
        mm, ss = divmod(int(s.start), 60)
        lines.append(f"[{mm:02d}:{ss:02d}] {s.text}")
    return "\n".join(lines)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def analyze(api_key: str, model: str, url: str, mode: str, lang: str, depth: str):
    client = genai.Client(api_key=api_key)
    prompt = REPORT_TEMPLATE.format(lang=lang, depth_note=DEPTH_NOTES[depth])

    if mode == "视频模式":
        parts = [
            types.Part(file_data=types.FileData(file_uri=url)),
            types.Part(text=prompt),
        ]
    else:
        transcript = fetch_transcript(extract_video_id(url))
        parts = [types.Part(text=f"以下是视频字幕（带时间戳）：\n\n{transcript}\n\n{prompt}")]

    resp = client.models.generate_content(
        model=model,
        contents=types.Content(role="user", parts=parts),
        config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT, temperature=0.2),
    )
    return resp.text or ""


def split_report(text: str):
    """把报告正文和最后的 json 标的列表拆开"""
    blocks = list(re.finditer(r"```json\s*(\{.*?\})\s*```", text, re.S))
    tickers = []
    if blocks:
        last = blocks[-1]
        try:
            tickers = json.loads(last.group(1)).get("tickers", [])
        except json.JSONDecodeError:
            pass
        text = text[: last.start()].rstrip()
    return text, tickers


@st.cache_data(ttl=900, show_spinner=False)
def market_snapshot(symbols: tuple):
    rows = []
    for sym in symbols:
        try:
            hist = yf.Ticker(sym).history(period="1y", auto_adjust=True)["Close"].dropna()
            if hist.empty:
                raise ValueError("no data")
            last = hist.iloc[-1]

            def chg(days):
                if len(hist) <= days:
                    return None
                return round((last / hist.iloc[-days - 1] - 1) * 100, 2)

            rows.append({
                "代码": sym,
                "最新价": round(float(last), 4),
                "1个月 %": chg(21),
                "3个月 %": chg(63),
                "1年 %": chg(len(hist) - 1),
                "距52周高点 %": round((last / hist.max() - 1) * 100, 2),
                "数据日期": hist.index[-1].strftime("%Y-%m-%d"),
            })
        except Exception:
            rows.append({"代码": sym, "最新价": None, "数据日期": "取不到数据（代码可能有误）"})
    return pd.DataFrame(rows)


def to_html(md_text: str, title: str):
    import markdown  # streamlit 自带依赖

    body = markdown.markdown(md_text, extensions=["tables", "fenced_code"])
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;
max-width:900px;margin:40px auto;padding:0 20px;line-height:1.7;color:#222}}
table{{border-collapse:collapse;width:100%;margin:12px 0;font-size:14px}}
th,td{{border:1px solid #ccc;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f3f4f6}}h1{{border-bottom:2px solid #222;padding-bottom:8px}}
h2{{margin-top:32px;border-bottom:1px solid #ddd;padding-bottom:4px}}</style></head>
<body>{body}</body></html>"""


# ----------------------------------------------------------------------------
# 界面
# ----------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ 设置")
    api_key = get_api_key() or st.text_input(
        "Gemini API Key", type="password", help="免费申请：https://aistudio.google.com/apikey"
    )
    model = None
    if api_key:
        try:
            models = list_models(api_key)
            model = st.selectbox("模型", models, help="Flash 系列免费额度最宽松；Pro 更强但免费次数少")
        except Exception as e:
            st.error(f"API Key 无法使用：{e}")
    mode = st.radio(
        "分析方式", ["视频模式", "字幕模式"],
        help="视频模式：Gemini 直接看视频（画面里的图表也能读）。\n"
             "字幕模式：只读字幕，省额度、适合很长的视频；部署到云端时可能被 YouTube 拦截。",
    )
    lang = st.selectbox("报告语言", ["简体中文", "English", "Bahasa Melayu"])
    depth = st.radio("详细程度", ["标准", "深度"], horizontal=True)
    st.caption("⚠️ Gemini 免费版的输入数据可能被 Google 用于改进产品，不要放私人内容。")

st.title("📈 YouTube 金融视频分析器")
st.caption("贴上金融/市场类 YouTube 链接 → 生成研究报告 + 标的最新行情。仅供研究参考，不构成投资建议。")

url = st.text_input("YouTube 链接", placeholder="https://www.youtube.com/watch?v=...")
go = st.button("开始分析", type="primary", disabled=not (url and model))

if go:
    vid = extract_video_id(url)
    if not vid:
        st.error("链接格式不对，请贴完整的 YouTube 链接。")
        st.stop()
    clean_url = f"https://www.youtube.com/watch?v={vid}"
    st.video(clean_url)

    with st.spinner("AI 正在看视频并写报告，长视频可能要 1–3 分钟…"):
        try:
            raw = analyze(api_key, model, clean_url, mode, lang, depth)
        except Exception as e:
            msg = str(e)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                st.error("免费额度用完或请求太频繁。等一分钟再试，或换一个 Flash 模型 / 改用字幕模式。")
            elif mode == "字幕模式":
                st.error(f"抓不到字幕（视频可能没字幕，或 YouTube 拦截了请求）。请改用视频模式。\n\n{msg}")
            else:
                st.error(f"分析失败：{msg}\n\n视频要是公开的；超长视频可以改用字幕模式。")
            st.stop()

    report, tickers = split_report(raw)
    st.session_state["result"] = {"report": report, "tickers": tickers, "vid": vid}

res = st.session_state.get("result")
if res:
    tab1, tab2 = st.tabs(["📄 研究报告", "💹 标的行情"])
    with tab1:
        st.markdown(res["report"])
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        c1, c2 = st.columns(2)
        c1.download_button("下载 Markdown", res["report"], f"report_{res['vid']}_{stamp}.md")
        c2.download_button(
            "下载 HTML（浏览器打开后可打印成 PDF）",
            to_html(res["report"], f"视频研究报告 {res['vid']}"),
            f"report_{res['vid']}_{stamp}.html", mime="text/html",
        )
    with tab2:
        if res["tickers"]:
            st.caption("视频中提到的标的的最新行情，可用来对照主讲人的说法是否过时。代码由 AI 识别，请自行确认。")
            names = {t["symbol"]: t.get("name", "") for t in res["tickers"] if t.get("symbol")}
            df = market_snapshot(tuple(names))
            df.insert(1, "名称", df["代码"].map(names))
            st.dataframe(df, hide_index=True, use_container_width=True)
        else:
            st.info("视频中没有识别到可交易标的。")
