# 📈 YouTube 金融视频分析器

贴上金融/市场类 YouTube 链接 → Gemini AI 看完视频 → 生成专业研究报告，并附上视频中提到的标的的最新行情。

- **AI**：Google Gemini API（免费额度），直接读取 YouTube 链接
- **行情**：yfinance（免费），支持美股、Bursa（.KL）、印尼（.JK）、港股（.HK）、加密货币
- **部署**：Streamlit Community Cloud（免费），手机也能用

## 报告内容
1. 一句话结论　2. 视频概况　3. 核心观点（带时间戳）　4. 涉及标的表
5. 说法核查清单（事实 / 观点 / 预测）　6. 论证质量评分　7. 利益冲突提示
8. 宏观背景　9. 后续研究问题　＋ 标的最新行情表，可下载 Markdown / HTML

## 部署上线（免费）
1. 到 https://aistudio.google.com/apikey 申请 Gemini API Key
2. 到 https://share.streamlit.io 用 GitHub 登录（第一次会要求授权访问私有 repo，点同意）
3. **Create app** → **Deploy a public app from GitHub**
   - Repository: `lowjunren9910-creator/yt-finance-analyzer`
   - Branch: `main`
   - Main file path: `app.py`
4. 点 **Advanced settings** → Secrets 填入：
   ```toml
   GEMINI_API_KEY = "你的key"
   APP_PASSWORD = "自己设一个密码"
   ```
5. **Deploy**，等 2–3 分钟就有网址，手机浏览器打开即可用

> 设了 `APP_PASSWORD` 之后，打开网址要先输入密码，别人就不能用你的免费额度。

## 本机运行
```bash
pip install -r requirements.txt
streamlit run app.py
```

## 修改报告格式
修改 `app.py` 顶部的 `SYSTEM_PROMPT` 和 `REPORT_TEMPLATE`。推送到 GitHub 后，Streamlit Cloud 会自动更新。
