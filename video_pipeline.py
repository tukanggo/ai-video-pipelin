import os
import re
import time
import json
import random
import asyncio
import urllib.parse
import xml.etree.ElementTree as ET

import requests
import edge_tts
import google.generativeai as genai


# ==================== 1. 配置与环境变量 ====================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
NOTION_API_KEY = os.environ.get("NOTION_API_KEY")
GITHUB_REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "tukanggo/ai-video-pipeline")
DATABASE_ID = os.environ.get("NOTION_DATABASE_ID", "401e3e5446a9805ea91ddcbb6942de7a")
MODEL_NAME = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")

if not GEMINI_API_KEY:
    raise ValueError("❌ 错误：未检测到 GEMINI_API_KEY 环境变量，请在环境变量或 Secrets 中配置。")

genai.configure(api_key=GEMINI_API_KEY)


# ==================== 2. 热点采集（RSS + 关键词过滤 + 本地痛点兜底） ====================
def fetch_malaysia_hot_topics(max_items: int = 6) -> list[str]:
    """
    从公开 RSS 抓取马来西亚本地资讯，筛选与家居、房产、气候、成本相关的热点线索；
    抓取失败或无匹配时自动降级为本地真实生活与装修痛点。
    """
    rss_urls = [
        "https://www.malaysiakini.com/rss/en/news.xml",
        "https://www.thestar.com.my/rss/News/Nation",
    ]
    keywords = [
        "house", "home", "property", "housing", "flood", "rain", "weather",
        "heat", "electricity", "tnb", "cost", "loan", "renovation", "condo",
        "terrace", "apartment", "inflation", "price", "monsoon", "damp"
    ]
    collected: list[str] = []

    for url in rss_urls:
        try:
            resp = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                continue
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item"):
                title_el = item.find("title")
                if title_el is not None and title_el.text:
                    title = title_el.text.strip()
                    lower_t = title.lower()
                    if any(k in lower_t for k in keywords) and title not in collected:
                        collected.append(title)
                if len(collected) >= max_items:
                    break
        except Exception as e:
            print(f"⚠️ RSS 抓取跳过 ({url}): {e}")

    if not collected:
        collected = [
            "马来西亚雨季湿度偏高，室内墙角、衣柜与木作容易返潮发霉",
            "装修预算有限时，如何取舍硬装与软装避免后期返工",
            "拿钥匙验房与交接阶段，常见排水坡度、渗水与尺寸偏差排查",
        ]

    return collected[:max_items]


# ==================== 3. 去重清单（读取 Notion 历史标题与高频词） ====================
def get_recent_titles_and_banned_words(limit: int = 20) -> tuple[list[str], list[str]]:
    titles: list[str] = []
    if NOTION_API_KEY and DATABASE_ID:
        url = f"https://api.notion.com/v1/databases/{DATABASE_ID}/query"
        headers = {
            "Authorization": f"Bearer {NOTION_API_KEY}",
            "Content-Type": "application/json",
            "Notion-Version": "2022-06-28",
        }
        payload = {
            "page_size": limit,
            "sorts": [{"timestamp": "created_time", "direction": "descending"}],
        }
        try:
            res = requests.post(url, json=payload, headers=headers, timeout=15)
            if res.status_code == 200:
                for page in res.json().get("results", []):
                    t_list = page.get("properties", {}).get("Name", {}).get("title", [])
                    if t_list:
                        txt = t_list[0].get("plain_text", "").strip()
                        if txt:
                            titles.append(txt)
            else:
                print(f"⚠️ 查询 Notion 历史返回状态码 {res.status_code}，跳过历史去重")
        except Exception as e:
            print(f"⚠️ 读取 Notion 历史标题失败，跳过自动去重: {e}")

    candidate_words = [
        "干湿分离", "老排屋", "双层排屋", "厨房", "Japandi",
        "防潮", "防白蚁", "逆袭", "大改造"
    ]
    joined = "\n".join(titles)
    overused = [w for w in candidate_words if joined.count(w) >= 2]
    return titles, overused


# ==================== 4. 维度轮换矩阵 ====================
DIMENSION_MATRIX = {
    "property_type": [
        "单层/双层排屋 (Terrace)",
        "高楼公寓 (Condo/Apartment)",
        "半独立式 (Semi-D)",
        "新房 VP 验房与交接阶段",
        "二手老屋局部翻新",
    ],
    "space_focus": [
        "玄关与鞋柜通风除臭",
        "卫生间防漏与排水坡度",
        "客厅西晒隔热与电视墙走线",
        "阳台/后院洗衣与晾晒动线",
        "楼梯下畸零空间与储物",
        "睡房衣柜防潮与灯光层次",
        "冷气管线隐藏与配电箱规划",
    ],
    "conflict_angle": [
        "预算卡死时的取舍抉择",
        "施工顺序做反导致的返工风险",
        "颜值美观 vs 日常清洁维护成本",
        "尺寸测量偏差引发的卡顿问题",
        "雨季湿热气候下的材料耐受度",
    ],
}


def pick_rotation_dimensions() -> dict[str, str]:
    return {
        "property_type": random.choice(DIMENSION_MATRIX["property_type"]),
        "space_focus": random.choice(DIMENSION_MATRIX["space_focus"]),
        "conflict_angle": random.choice(DIMENSION_MATRIX["conflict_angle"]),
    }


# ==================== 5. 生成防同质化 7 幕装修脚本 ====================
def generate_script_json() -> tuple[str, str, list[str], str]:
    print("📌 正在采集马来西亚热点、读取 Notion 历史去重并生成全新切角的 7 幕脚本...")

    hot_topics = fetch_malaysia_hot_topics(max_items=6)
    recent_titles, overused_words = get_recent_titles_and_banned_words(limit=20)
    dims = pick_rotation_dimensions()

    topics_block = "\n".join([f"- {t}" for t in hot_topics])
    history_block = "\n".join([f"- {t}" for t in recent_titles]) if recent_titles else "暂无历史记录"
    banned_list = list(dict.fromkeys(overused_words + [
        "神仙", "绝绝子", "质感拉满", "高级感爆棚", "逆袭天花板", "秒变"
    ]))
    banned_str = "、".join(banned_list)

    model = genai.GenerativeModel(
        model_name=MODEL_NAME,
        generation_config={
            "response_mime_type": "application/json",
            "temperature": 0.85,
        },
    )

    prompt = f"""
你是一位在马来西亚实战多年的室内设计与装修避坑顾问。请结合今日马来西亚本地热点/生活背景，创作一期约 60 秒、有真实冲突感和实用干货的 7 幕短视频脚本。

【今日马来西亚本地热点/背景线索（择一自然切入，严禁生硬凑字）】
{topics_block}

【本期强制切入维度（必须严格围绕执行）】
- 房型场景：{dims["property_type"]}
- 空间焦点：{dims["space_focus"]}
- 核心冲突：{dims["conflict_angle"]}

【历史已发选题（严禁撞车！以下出现过的核心卖点、标题句式、空间组合禁止重复）】
{history_block}

【反套话禁令（违反即不合格）】
1. 严禁出现以下词汇或近期高频重复词：{banned_str}
2. 禁止只讲“改完很漂亮”，必须讲清楚**为什么这样改、放弃了什么、如果不注意会踩什么坑**。
3. 口播台词（voiceover）必须像真人对朋友说话，使用短句（每句约 12-22 字），贴近马来西亚华人日常听感，避免书面腔。

【7 幕节奏与视觉绑定要求】
严格拆分为 7 幕（00:00 - 01:00），每幕只讲 1 个具体画面重点：
- 第 1-2 幕（00:00 - 00:15）：直接抛出“{dims["conflict_angle"]}”的现场痛点或反常识提醒（前 3 秒抓人）。
- 第 3-5 幕（00:15 - 00:45）：拆解施工顺序、尺寸标准或材料取舍与避坑细节。
- 第 6-7 幕（00:45 - 01:00）：总结落地使用体验 + 给屋主的一句检查提醒。

【生图与生视频提示词规范】
- image_prompt（英文）：9:16 竖屏真实室内摄影，写清具体物体、材质纹理、自然光影、镜头景别，与当幕 voiceover 内容严格对应。
- video_prompt（英文）：基于 image_prompt 描述克制的镜头运动与微动态（如 slow camera push-in, subtle lighting shift, gentle hand movement），避免大幅度人物动作防止画面变形。

请严格输出合法 JSON：
{{
  "title": "不超过 26 字的标题，点明冲突或避坑点",
  "diff_summary": "一句话说明本期与历史选题及维度轮换的差异",
  "acts": [
    {{
      "act_number": "第一幕",
      "time": "00:00 - 00:07",
      "voiceover": "纯中文口播台词...",
      "sfx": "音效描述...",
      "image_prompt": "9:16 vertical architectural photography, ...",
      "video_prompt": "9:16 vertical video, ..."
    }}
  ]
}}
"""

    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = model.generate_content(prompt)
            data = json.loads(response.text)

            acts = data.get("acts", [])
            if len(acts) != 7:
                raise ValueError(f"幕数不符合预期（当前 {len(acts)} 幕，需要 7 幕）")

            diff_summary = data.get("diff_summary", "")
            if diff_summary:
                print(f"💡 本期差异化切入点：{diff_summary}")

            markdown_script = f"# {data['title']}\n\n"
            markdown_script += (
                f"> 💡 **本期切入维度**：{dims['property_type']} | "
                f"{dims['space_focus']} | {dims['conflict_angle']}\n\n"
            )
            if diff_summary:
                markdown_script += f"> 🔍 **差异说明**：{diff_summary}\n\n"

            for act in acts:
                markdown_script += f"📌 **{act['act_number']}**\n"
                markdown_script += f"⏱️ **时间轴**: {act['time']}\n"
                markdown_script += f"🎙️ **口播旁白 (Voiceover)**: {act['voiceover']}\n"
                markdown_script += f"🎵 **音效 (SFX)**: {act['sfx']}\n"
                markdown_script += f"🖼️ **第一步：生图提示词**: > {act['image_prompt']}\n"
                markdown_script += f"🎥 **第二步：生视频提示词**: > {act['video_prompt']}\n\n---\n\n"

            prompts = [act["image_prompt"] for act in acts]
            pure_voiceovers = " ".join([act["voiceover"].strip() for act in acts if act.get("voiceover")])
            return data["title"], markdown_script, prompts, pure_voiceovers

        except Exception as e:
            if attempt < max_retries - 1:
                print(f"⚠️ 生成 JSON 脚本出错 ({e})，5 秒后重试...")
                time.sleep(5)
            else:
                raise e


# ==================== 6. 串行防流控渲染全部 7 张高清图 ====================
def generate_images_from_prompts(prompts: list[str]) -> list[str]:
    print(f"✨ 成功获取到 {len(prompts)} 个独立分镜 Prompt，开始依次渲染全部 {len(prompts)} 张高清图...")

    generated_files: list[str] = []
    total = len(prompts)

    for idx, prompt_text in enumerate(prompts, start=1):
        filename = f"scene_image_{idx}.jpg"
        hd_prompt = (
            f"{prompt_text}, highly detailed, architectural interior photography, "
            f"photorealistic, 8k resolution, cinematic lighting"
        )
        print(f"🖼️ 正在渲染第 {idx}/{total} 幕高清图 ({filename})...")

        encoded_prompt = urllib.parse.quote(hd_prompt)
        image_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1080&height=1920&nologo=true"

        success = False
        for attempt in range(1, 6):
            try:
                res = requests.get(image_url, timeout=60)
                if res.status_code == 200 and len(res.content) > 15000:
                    with open(filename, "wb") as f:
                        f.write(res.content)
                    print(f"   ✅ {filename} 渲染并保存成功 ({len(res.content) // 1024} KB)")
                    generated_files.append(filename)
                    success = True
                    break
                else:
                    print(f"   ⚠️ 第 {idx} 幕尝试 {attempt} 失败 (状态码: {res.status_code})，重试中...")
            except Exception as e:
                print(f"   ⚠️ 第 {idx} 幕尝试 {attempt} 异常 ({e})，重试中...")

            time.sleep(5 * attempt)

        if not success:
            print(f"   ❌ {filename} 连续重试后依然生成失败，尝试使用已生成的上一张/首张图兜底...")
            fallback_source = generated_files[-1] if generated_files else None
            if fallback_source and os.path.exists(fallback_source):
                with open(fallback_source, "rb") as src, open(filename, "wb") as dst:
                    dst.write(src.read())
                print(f"   🔄 已将 {filename} 通过 {fallback_source} 兜底。")
                generated_files.append(filename)

        time.sleep(4)

    return generated_files


# ==================== 7. Edge-TTS 语音合成 ====================
async def text_to_speech(text: str, output_filename: str = "voiceover.mp3") -> None:
    if not text or len(text.strip()) < 5:
        text = "欢迎来到本期马来西亚房屋改造分享，让我们一起打造实用又安心的居住空间。"

    print(f"🔊 正在使用 Edge-TTS 合成语音 (有效字数: {len(text)})...")
    voice = "zh-CN-XiaoxiaoNeural"

    for attempt in range(3):
        try:
            safe_text = re.sub(r"[\r\n\t]+", " ", text).strip()
            communicate = edge_tts.Communicate(safe_text, voice)
            await communicate.save(output_filename)

            if os.path.exists(output_filename) and os.path.getsize(output_filename) > 1024:
                print(f"✅ 语音合成成功: {output_filename}")
                return
        except Exception as e:
            print(f"⚠️ TTS 异常: {e}，重试中...")
        await asyncio.sleep(3)

    raise RuntimeError("❌ 致命错误：Edge-TTS 无法生成有效的 MP3 文件。")


# ==================== 8. Notion 动态按幕多图排版同步 ====================
def split_text_into_chunks(text: str, max_length: int = 1900) -> list[str]:
    return [text[i:i + max_length] for i in range(0, len(text), max_length)]


def save_to_notion_with_all_media(
    topic_title: str,
    script_content: str,
    image_files: list[str],
    audio_filename: str = "voiceover.mp3",
) -> None:
    if not NOTION_API_KEY:
        print("⚠️ 未设置 NOTION_API_KEY，跳过写入 Notion。")
        return

    print("📤 正在将完整脚本、分幕高清图与音频播放器同步写入 Notion...")

    url = "https://api.notion.com/v1/pages"
    headers = {
        "Authorization": f"Bearer {NOTION_API_KEY}",
        "Content-Type": "application/json",
        "Notion-Version": "2022-06-28",
    }

    timestamp = int(time.time())
    audio_public_url = (
        f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}/main/{audio_filename}?v={timestamp}"
    )

    script_chunks = split_text_into_chunks(script_content, max_length=1900)
    rich_text_array = [{"type": "text", "text": {"content": chunk}} for chunk in script_chunks]

    children_blocks = []
    for img in image_files:
        img_public_url = (
            f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}/main/{img}?v={timestamp}"
        )
        children_blocks.append({
            "object": "block",
            "type": "image",
            "image": {
                "type": "external",
                "external": {"url": img_public_url},
            },
        })

    children_blocks.append({
        "object": "block",
        "type": "audio",
        "audio": {
            "type": "external",
            "external": {"url": audio_public_url},
        },
    })

    payload = {
        "parent": {"database_id": DATABASE_ID},
        "properties": {
            "Name": {"title": [{"text": {"content": topic_title}}]},
            "Script": {"rich_text": rich_text_array},
        },
        "children": children_blocks,
    }

    response = requests.post(url, json=payload, headers=headers, timeout=20)
    if response.status_code == 200:
        print(f"🎉 Success: '{topic_title}' 及其 {len(image_files)} 张分幕高清图与音频已成功同步至 Notion！")
    else:
        print(f"❌ Error: 写入 Notion 失败 -> {response.text}")


# ==================== 主程序入口 ====================
if __name__ == "__main__":
    for f in os.listdir("."):
        if f.startswith("scene_image_") and f.endswith(".jpg"):
            try:
                os.remove(f)
            except OSError:
                pass

    title, script, prompts, pure_voiceovers = generate_script_json()
    asyncio.run(text_to_speech(pure_voiceovers, "voiceover.mp3"))
    image_files = generate_images_from_prompts(prompts)
    save_to_notion_with_all_media(title, script, image_files, "voiceover.mp3")
