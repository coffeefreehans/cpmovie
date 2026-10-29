import os
import re
from typing import Dict, List, Optional

class SEOGenerator:
    """
    YouTube 短剧出海文案资料包核心引擎：
    - 针对中文剧名与题材，自动匹配剧情爽点与出海高权重词汇
    - 生成中英文双语爆款标题（英文出海、中文全集、中英双语、海外高悬念）
    - 生成中英双语完整视频简介（剧情梗概、剧集规格、章节进度、版权免责、互动号召）
    - 生成符合 YouTube Studio 后台 500 字符限制的标准逗号分隔标签 (Tags)
    - 生成可一键直接发布的全套 YouTube 发布资料包
    """

    THEME_KEYWORDS = [
        # 保姆 / 豪门逆袭
        (r"保姆|家政|扫地|佣人|厨娘|后妈|替嫁", {
            "genre_cn": "豪门打脸 / 爆笑逆袭",
            "genre_en": "Billionaire Romance / Comedy / Hidden Identity",
            "en_name": "The Secret Billionaire Housekeeper",
            "cn_hook": "小保姆爆笑整顿顶级豪门",
            "en_hook": "A humble housekeeper shocks the entire billionaire family with her true identity"
        }),
        # 战神 / 修仙 / 玄幻
        (r"神皇|战神|至尊|无敌|修仙|武林|宗门|天尊|逆天|仙尊|修道", {
            "genre_cn": "玄幻爽剧 / 狂暴逆袭",
            "genre_en": "Wuxia / Fantasy / Invincible War God",
            "en_name": "The Invincible God of War",
            "cn_hook": "战神觉醒横推诸天，一怒屠神",
            "en_hook": "The exiled god awakens the ultimate divine power and slays all enemies"
        }),
        # 闪婚 / 总裁 / 豪门甜宠
        (r"闪婚|总裁|豪门|千金|少爷|夫人|千亿|离婚|孕吐|带崽|娇妻|前夫|前妻", {
            "genre_cn": "都市商战 / 闪婚甜宠",
            "genre_en": "Urban Romance / CEO Love / Secret Marriage",
            "en_name": "Billionaire's Secret Bride",
            "cn_hook": "闪婚千亿继承人，被全家宠上天",
            "en_hook": "Married to a billionaire heir in secret, showered with absolute love"
        }),
        # 搞笑 / 疯批 / 读心术
        (r"搞笑|爆笑|搞笑了|疯批|偷听|心声|吃瓜|发疯", {
            "genre_cn": "爆笑喜剧 / 治愈解压",
            "genre_en": "Hilarious Comedy / Family Chaos / Mind Reading",
            "en_name": "The Hilarious Family Show",
            "cn_hook": "全员沙雕搞笑，高能名场面笑到胃痛",
            "en_hook": "The craziest family comedy where everyone goes wild with hilarious chaos"
        }),
        # 古装 / 王爷 / 穿越
        (r"王爷|王妃|皇上|皇后|冷宫|穿越|重生成|庶女|嫡女", {
            "genre_cn": "古风穿越 / 权谋逆袭",
            "genre_en": "Historical Drama / Time Travel / Palace Intrigue",
            "en_name": "The Reborn Princess",
            "cn_hook": "穿越弃妃逆袭翻盘，惊艳天下",
            "en_hook": "The abandoned princess returns to power and shocks the royal palace"
        })
    ]

    DEFAULT_THEME = {
        "genre_cn": "热播逆袭 / 爆款短剧",
        "genre_en": "Binge-Watch Short Drama / Revenge & Drama",
        "en_name": "The Legend Returns",
        "cn_hook": "全程高能反转停不下来",
        "en_hook": "A breathtaking story of revenge, mystery and unexpected triumph"
    }

    @classmethod
    def analyze_theme(cls, title: str) -> Dict[str, str]:
        t = title.lower()
        for pattern, data in cls.THEME_KEYWORDS:
            if re.search(pattern, t):
                return data
        return cls.DEFAULT_THEME

    @classmethod
    def generate_youtube_kit(cls, chinese_title: str, ep_count: int = 86, keywords: str = "") -> Dict:
        c_title = chinese_title.strip() or "热播短剧大片"
        theme = cls.analyze_theme(c_title)
        
        # 用户自定义爽点关键词优先融合
        if keywords.strip():
            kw = keywords.strip()
            theme["cn_hook"] = f"{kw}，高能反转停不下来"
            theme["en_hook"] = f"An epic journey of {kw} and shocking twists"

        ep_num = ep_count if ep_count > 0 else 80
        ep_str = f"01-{ep_num:02d}集"
        ep_en = f"Complete Ep 1-{ep_num}"

        # 1. 4 套 YouTube 爆款标题（英文出海、中文全集、中英双语、海外高悬念）
        t_en = f"[ENG SUB] Full Movie: {theme['en_name']} | {ep_en} Binge Watch | Chinese Short Drama"
        t_cn = f"【全集完整版】《{c_title}》{ep_str} 4K长片无删减 | {theme['cn_hook']} 一口气看完！"
        t_bi = f"【Full Movie】《{c_title}》全集 4K 完整长片 | {theme['en_name']} ({ep_en}) Eng Sub"
        t_hk = f"{theme['en_hook']} | 《{c_title}》Full Drama ({ep_en})"
        all_titles = [t_en, t_cn, t_bi, t_hk]

        # 2. 中文视频文案（剧情梗概 + 规格信息 + 互动提示）
        cn_desc = (
            f"🎬 【剧情故事梗概】\n"
            f"《{c_title}》全网热播超爽短剧！{theme['cn_hook']}，节奏紧凑、反转连连，带来极致畅快的观影体验！\n\n"
            f"📌 【剧集规格】\n"
            f"- 剧集名称：《{c_title}》\n"
            f"- 题材类型：{theme['genre_cn']}\n"
            f"- 剧集规模：共 {ep_num} 集完整长片大合集 (无删减版)\n"
            f"- 画质规格：1080p / 4K Ultra HD 官方原生画质\n"
            f"- 字幕支持：官方高清内嵌原汁原味字幕\n\n"
            f"🔔 【互动支持】\n"
            f"✨ 喜欢本剧的小伙伴请【点赞👍、评论💬、分享↗️、订阅🔔】支持我们！\n"
            f"开启小铃铛，第一时间获取每日最新短剧长片更新！"
        )

        # 3. 英文出海文案（Storyline + Disclaimer + Call to Action）
        en_desc = (
            f"🎬 [Storyline / Synopsis]\n"
            f'Welcome to watch the complete full movie of "{c_title}" ({theme["en_name"]})!\n'
            f"{theme['en_hook']}. Enjoy this dramatic and emotional binge-watch compilation!\n\n"
            f"📌 [Series Details]\n"
            f"- Title: {c_title} ({theme['en_name']})\n"
            f"- Genre: {theme['genre_en']}\n"
            f"- Episodes: {ep_en} (Full Compilation)\n"
            f"- Quality: 1080p / 4K UHD Original Quality\n"
            f"- Subtitles: English & Chinese Subtitles\n\n"
            f"🔔 [Subscribe & Support]\n"
            f"✨ If you enjoyed this video, please LIKE, SHARE, and SUBSCRIBE for more daily drama compilations!\n"
            f"Turn on notifications to never miss an update!\n\n"
            f"⚠️ [Copyright Disclaimer]\n"
            f"Copyright Disclaimer Under Section 107 of the Copyright Act 1976, allowance is made for 'fair use' for purposes such as criticism, comment, news reporting, teaching, scholarship, and research. All rights belong to their respective owners."
        )

        # 4. 中英文标签与话题 (Hashtags)
        clean_tag_title = re.sub(r"[^\w\u4e00-\u9fa5]", "", c_title)
        cn_hashtags = f"#短剧 #全集完整版 #短剧合集 #{clean_tag_title} #一口气看完 #爆款短剧 #逆袭爽剧"
        clean_en_name = re.sub(r"[^\w]", "", theme["en_name"])
        en_hashtags = f"#ShortDrama #FullMovie #ChineseDrama #EngSub #BingeWatch #{clean_en_name} #Episode1"
        all_hashtags = f"{cn_hashtags} {en_hashtags}"

        # 5. YouTube Studio 后台标签栏专属 500 字符逗号格式 Tags
        yt_tags = [
            c_title, "短剧", "短剧全集", "完整版长片", "一口气看完", "短剧推荐", "逆袭短剧",
            "short drama", "full movie", "chinese drama", "eng sub", "chinese short drama",
            "drama compilation", "binge watch", theme['genre_en'].split()[0].lower(), f"episode 1-{ep_num}"
        ]
        yt_tags_str = ", ".join(yt_tags)

        # 6. 一键直接发布的【YouTube 官方全套发布资料包】
        full_kit_text = (
            f"============================================================\n"
            f"🎬 【YouTube 视频发布全套资料包】\n"
            f"短剧名称：《{c_title}》 (共 {ep_num} 集全集长片版)\n"
            f"============================================================\n\n"
            f"【1. 推荐 YouTube 视频标题 (可直接使用)】\n"
            f"{t_en}\n\n"
            f"备选中文标题：\n"
            f"{t_cn}\n\n"
            f"备选双语标题：\n"
            f"{t_bi}\n\n"
            f"【2. YouTube 视频说明与简介 (Description 复制直接粘贴到后台)】\n"
            f"❤️❤️ 欢迎观看《{c_title}》全集完整版高清长片！❤️❤️\n"
            f"Welcome to watch the complete full movie compilation of \"{c_title}\"!\n\n"
            f"{cn_desc}\n\n"
            f"------------------------------------------------------------\n"
            f"{en_desc}\n\n"
            f"------------------------------------------------------------\n"
            f"{all_hashtags}\n\n"
            f"============================================================\n"
            f"【3. YouTube Studio 后台标签 (Tags) - 复制直接粘贴到后台标签栏】\n"
            f"{yt_tags_str}\n"
            f"============================================================\n"
        )

        return {
            "titles": all_titles,
            "cn_titles": [t_cn],
            "en_titles": [t_en],
            "bilingual_titles": [t_bi],
            "tags": yt_tags_str,
            "yt_tags_str": yt_tags_str,
            "cn_desc": cn_desc,
            "en_desc": en_desc,
            "description": f"{cn_desc}\n\n--------------------\n\n{en_desc}\n\n{all_hashtags}",
            "all_hashtags": all_hashtags,
            "full_kit_text": full_kit_text,
            "c_title": c_title,
            "ep_num": ep_num
        }

    @classmethod
    def generate_seo_package(cls, chinese_title: str = "", keywords: str = "", ep_range: str = "Full Season (1-80)") -> Dict:
        """向后兼容接口"""
        m = re.search(r"(\d+)", ep_range)
        ep_count = int(m.group(1)) if m else 80
        return cls.generate_youtube_kit(chinese_title=chinese_title, ep_count=ep_count, keywords=keywords)
