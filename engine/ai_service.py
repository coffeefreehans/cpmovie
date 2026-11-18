import os
import json
import time
import requests
import re
from typing import Dict, Any, Optional, Tuple, List
from PIL import Image
import io
from engine.config_store import load_json_config, save_json_config, get_base_dir, get_user_data_dir

SETTINGS_FILE = os.path.join(get_user_data_dir(), "ai_settings.json")
AI_CACHE_DIR = os.path.join(get_base_dir(), "cache", "ai_backgrounds")

DEFAULT_PROVIDERS = {
    "custom": {
        "name": "自定义 / OpenAI 兼容接口",
        "base_url": "https://api.openai.com/v1",
        "default_model": "dall-e-3",
        "models": ["dall-e-3", "dall-e-2"]
    },
    "openai": {
        "name": "OpenAI 官方接口",
        "base_url": "https://api.openai.com/v1",
        "default_model": "dall-e-3",
        "models": ["dall-e-3"]
    }
}

GENRE_PROMPTS = {
    "古装宫廷": "cinematic movie poster shot, magnificent ancient Chinese imperial palace grand hall at sunset, charismatic handsome Chinese emperor / prince in ornate embroidered gold dragon robes and elegant noble consort in flowing silk hanfu, intense dramatic gaze, warm lantern and candlelight, volumetric cinematic lighting, photorealistic masterpiece, 8k resolution, 16:9 widescreen, no watermark",
    "修仙玄幻": "cinematic movie poster shot, epic Chinese xianxia fantasy world, powerful handsome male immortal cultivator in flowing glowing robes standing on mystical mountain cliff, storm clouds with golden lightning, floating ancient runes and glowing sword energy, majestic volumetric lighting, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no watermark",
    "都市豪门": "cinematic movie poster shot, luxurious modern penthouse at night overlooking glowing city skyline through glass wall, handsome charismatic billionaire CEO in sharp tailored black suit and elegant beautiful heroine, intense romantic and powerful tension, warm golden ambient lights, shallow depth of field, 8k resolution, photorealistic, 16:9 widescreen, no watermark",
    "战神修罗": "cinematic movie poster shot, epic dark battlefield under crimson twilight sky, battle-hardened handsome warrior commander in dark armor with burning red aura, fiery floating embers and smoke, intense commanding presence, cinematic lighting, hyper-realistic, 8k resolution, 16:9 widescreen, no watermark",
    "青春校园": "cinematic movie poster shot, handsome high school youth and charming sweet female student in uniforms standing in sunlit school hallway, warm nostalgic golden hour sunbeams and soft bokeh, beautiful photorealistic anime aesthetic, 8k resolution, 16:9 widescreen, no watermark",
    "现代悬疑": "cinematic movie poster shot, moody dark rainy city street at midnight, mysterious handsome detective in trench coat under streetlamp with reflections on wet asphalt, cyan and magenta neon rim lights, atmospheric mist and shadows, cinematic noir thriller style, 8k resolution, 16:9 widescreen, no watermark",
    "现代甜宠": "cinematic movie poster shot, luxury aesthetic flower cafe patio in golden hour sunshine, handsome charming male lead and beautiful sweet female lead looking affectionately at each other, soft pastel colors, warm cozy romantic bokeh, cinematic commercial style, 8k resolution, 16:9 widescreen, no watermark",
    "年代怀旧": "cinematic movie poster shot, authentic 1970s-1980s Chinese retro brick courtyard at twilight, resolute young protagonist in vintage padded cotton jacket under warm kerosene lamp light, nostalgic film grain and dramatic chiaroscuro shadows, photorealistic masterpiece, 8k resolution, 16:9 widescreen, no watermark"
}

class DramaPromptSynthesizer:
    """
    智能剧集剧情视觉解构与艺术字标题提示词合成引擎
    深度剖析主副标题与剧情冲突，同时生成副标题看点与电影级3D艺术字封面提示词。
    """

    @classmethod
    def synthesize_subtitle(
        cls,
        drama_title: str = "",
        main_title: str = "",
        variant_idx: int = 0,
        plot_intro: str = "",
    ) -> str:
        """根据剧名、封面主标题或真实剧情简介，合成高冲击力 8~14 字中文短剧看点副标题"""
        raw_t = (main_title or drama_title or "短剧大片").strip()
        t = re.sub(r"[《》【】\[\]()（）]", "", raw_t).strip() or "热播短剧"
        match_src = f"{t} {plot_intro or ''}".strip()
        v = variant_idx % 3

        rules = [
            (["下葬", "病重", "病倒", "昏死", "七零", "70年", "六零", "八零", "年代"], [
                "父丧母病绝境 · 觉醒空间逆袭",
                "开局天崩绝境 · 觉醒空间救母",
                "重回七零年代 · 绝境翻盘暴富",
            ]),
            (["灾年", "荒年", "逃荒", "饥荒", "屯粮", "囤货", "养全家", "种田", "致富"], [
                "空间囤满粮 · 恶亲眼红求饶",
                "荒年开金仓 · 全家逆天改命",
                "绝境逆袭路 · 富甲一方",
            ]),
            (["太奶奶", "老祖宗", "太姥姥", "辈分", "老夫人", "家族荣耀"], [
                "辈分碾压全场 · 豪门齐俯首",
                "十八岁太奶奶 · 执掌家族权威",
                "少女容颜下 · 百年震慑全场",
            ]),
            (["预言家", "伪人", "怪谈", "末日", "末世", "丧尸", "深渊", "诡异", "异变", "惊悚"], [
                "唯一清醒者 · 逆天绝境反杀",
                "末日预言觉醒 · 谁能活到最后",
                "伪人暗藏身侧 · 真相令全场颤栗",
            ]),
            (["保姆", "亲妈", "搞笑", "管家", "女仆", "沙雕", "整顿豪门"], [
                "保姆整顿豪门 · 全家画风跑偏",
                "人前小保姆 · 真身份震碎三观",
                "反套路爆笑 · 霸总全家排排坐",
            ]),
            (["704分", "高考", "学霸", "状元", "金榜", "平步青云", "仕途", "满分"], [
                "金榜震全场 · 昔日嘲讽全打脸",
                "寒门出贵子 · 一战平步青云",
                "满分卷一出 · 全城大佬齐礼遇",
            ]),
            (["二婚", "前夫", "破防", "离婚", "打脸", "追妻", "火葬场", "悔不当初"], [
                "二婚嫁千亿财阀 · 前夫雨夜悔哭",
                "离婚华丽转身 · 渣男追妻火葬场",
                "女王加冕时刻 · 你已高攀不起",
            ]),
            (["霍总", "顾总", "傅总", "陆总", "沈总", "厉总", "总裁", "沉沦", "心动", "禁欲", "娇妻", "替身"], [
                "禁欲霸总失控 · 偏爱只给一人",
                "极限拉扯心动 · 全城羡煞独宠",
                "一念彻底沉沦 · 霸总化身护妻狂魔",
            ]),
            (["小镇", "异梦", "同床", "是非", "密事", "迷案", "命案", "追凶"], [
                "同床异梦背后 · 谁在掩盖真相",
                "小镇迷雾重重 · 一夜反转惊心",
                "枕边人藏秘密 · 高能步步逼近",
            ]),
            (["首辅", "娇娘", "王妃", "医妃", "皇后", "陛下", "国风", "锦绣", "庶女", "嫡女", "冷宫", "摄政王"], [
                "权臣铁血护妻 · 傲视满朝风云",
                "雪夜伞下并肩 · 只护她一世周全",
                "朝堂暗潮汹涌 · 独宠娇妻入骨",
            ]),
            (["战神", "修罗", "龙王", "兵王", "归来", "无敌", "杀神", "统帅", "天王"], [
                "王者霸气归来 · 百万铁骑齐跪迎",
                "龙威震慑全场 · 欺我亲友者必诛",
                "昔日蝼蚁归位 · 一战定鼎江山",
            ]),
            (["修仙", "神皇", "仙尊", "老魔", "长生", "九天", "逆天", "太古", "剑神", "宗门", "丹帝", "至尊"], [
                "万剑凌空归宗 · 一剑震碎九霄",
                "仙尊破关重临 · 诸天万界俯首",
                "以凡躯战神魔 · 逆天成道传奇",
            ]),
            (["校园", "青春", "校草", "校花", "同桌", "学长", "初恋"], [
                "盛夏双向奔赴 · 藏不住的心动",
                "橘色黄昏风起 · 重回青涩初恋",
                "细雨教室微光 · 唯你偏爱例外",
            ]),
        ]
        for keys, cands in rules:
            if any(k in match_src for k in keys):
                return cands[v]

        # 兜底：结合标题关键字动态提炼看点副标
        short_focus = t[:6] if len(t) > 6 else t
        fallback_subs = [
            f"全程高能反转 · 《{short_focus}》一口气看完",
            "身份震撼曝光 · 极度解气逆袭爽剧",
            "高潮名场面集结 · 错过遗憾整部",
        ]
        return fallback_subs[v]

    @staticmethod
    def _build_art_title_clauses(genre_name: str, title_txt: str, sub_txt: str) -> Tuple[str, str]:
        """构造更具电影海报冲击力的 3D 艺术字主副标题描写 (中文片段, 英文片段)"""
        if "古装" in genre_name:
            art_cn = (
                f"主标题「{title_txt}」采用霸气国风行楷书法与立体鎏金浮雕艺术字居中排版，"
                "笔锋飞白锐利、朱红金箔渐变配厚重黑金描边及微光星尘拖尾"
            )
            art_en = (
                f"featuring oversized imperial calligraphic 3D embossed molten-gold artistic title typography '{title_txt}' "
                "with sharp ink-brush strokes, crimson-gold foil gradient, heavy dark outline and subtle stardust rim highlights"
            )
        elif "战神" in genre_name:
            art_cn = (
                f"主标题「{title_txt}」采用凌厉狂野的3D金属战损裂纹立体艺术字设计，"
                "烈焰赤金渐变质感搭配厚重立体挤出阴影与飞溅火星特效"
            )
            art_en = (
                f"featuring explosive bold 3D chiseled battle-worn metallic artistic title typography '{title_txt}' "
                "with fiery crimson-gold bevels, heavy extrusion shadow and glowing flying sparks"
            )
        elif "修仙" in genre_name:
            art_cn = (
                f"主标题「{title_txt}」采用苍劲凌霄剑意3D悬浮玉金雕琢艺术字排版，"
                "自带仙灵流光外发光描边与破空剑芒锐利视觉冲击"
            )
            art_en = (
                f"featuring majestic celestial 3D sculpted jade-and-gold xianxia artistic title typography '{title_txt}' "
                "with ethereal luminous aura glow and razor-sharp sword-light accents"
            )
        elif "悬疑" in genre_name:
            art_cn = (
                f"主标题「{title_txt}」采用冷峻硬朗金属裂痕3D悬疑片头艺术字，"
                "暗银冷青撞色渐变叠加高对比霓虹辉光描边与戏剧立体投影"
            )
            art_en = (
                f"featuring bold high-contrast 3D cracked-chrome thriller movie title typography '{title_txt}' "
                "with eerie cyan-amber neon rim light and deep dramatic drop shadow"
            )
        elif "年代" in genre_name:
            art_cn = (
                f"主标题「{title_txt}」采用复古质感做旧鎏金3D立体时代艺术字排版，"
                "厚重金属拉丝倒角配合暖旧铜金渐变、深褐立体阴影与胶片微光质感"
            )
            art_en = (
                f"featuring bold vintage 3D embossed weathered-brass and warm-gold retro blockbuster title typography '{title_txt}' "
                "with brushed metallic bevels, deep sepia drop-shadow contour and subtle nostalgic film glow"
            )
        else:
            art_cn = (
                f"主标题「{title_txt}」采用好莱坞级超大号3D立体璀璨鎏金撞色艺术字设计，"
                "金属拉丝质感与高光倒角、立体厚度挤出及黑边锐利描边突出视觉重心"
            )
            art_en = (
                f"featuring eye-catching oversized 3D extruded brushed-gold and ivory blockbuster movie-poster artistic typography '{title_txt}' "
                "with glossy specular bevels, dramatic volumetric glare and crisp dark drop-shadow contour"
            )

        if sub_txt:
            art_cn += f"，副标题「{sub_txt}」化作流光描边窄幅霓虹艺术副标徽错落衬于主标题旁"
            art_en += f", paired cleanly with a glowing contrasting subtitle art-banner '{sub_txt}' layered beneath"

        return art_cn, art_en

    @classmethod
    def synthesize_prompt(
        cls,
        drama_title: str,
        preferred_genre: str = "",
        variant_idx: int = 0,
        main_title: str = "",
        sub_title: str = "",
    ) -> Tuple[str, str, str]:
        """
        根据封面标题设置（主标题 + 副标题看点）与剧名核心爽点，生成: (内部风格标识, 中文构图提示词, 英文专业生图Prompt)
        支持 variant_idx 循环输出多种电影构图视角（特写反差/全景史诗/情绪压迫感）
        """
        raw_t = (main_title or drama_title or "短剧大片").strip()
        t = re.sub(r"[《》【】\[\]()（）]", "", raw_t).strip()
        if not t:
            t = "热播短剧"

        sub_clean = re.sub(r"[《》【】\[\]()（）]", "", (sub_title or "")).strip()
        match_src = f"{t} {sub_clean}".strip()

        v = variant_idx % 3

        def _ret_match(genre_name: str, cn_txt: str, en_txt: str) -> Tuple[str, str, str]:
            art_cn, art_en = cls._build_art_title_clauses(genre_name, t, sub_clean)
            lead_cn = f"围绕《{t}》与「{sub_clean}」视觉构图：" if sub_clean else f"围绕《{t}》视觉构图："
            return (
                genre_name,
                f"{lead_cn}{cn_txt}；{art_cn}",
                f"{en_txt}, {art_en}",
            )

        # -1. 年代怀旧 / 六零七零八零 / 下乡知青 / 时代逆袭
        if any(k in match_src for k in ["一九七零", "一九八零", "一九六零", "一九九零", "七零", "六零", "八零", "九零", "70年", "80年", "年代", "知青", "下乡", "四合院", "供销社", "下葬"]):
            genre = "年代怀旧"
            variants = [
                (
                    "七八十年代北方青砖老旧四合院暮色，身穿洗白旧棉袄/粗布衣却眼神坚毅刚硬的青年主角逆光立于院中，屋檐昏黄煤油灯光映出屋内病弱家人与门外虎视眈眈的势利邻里，年代怀旧胶片质感与绝境逆袭张力",
                    "cinematic period drama poster shot, 1970s-1980s northern Chinese brick courtyard at dusk, determined young protagonist in worn vintage cotton jacket standing resolutely by warm kerosene lamp glow, frail family indoors and envious neighbors lurking outside, authentic retro film grain, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no watermark"
                ),
                (
                    "复古七零年代街头与老宅门前强烈对比构图，衣着朴素却气场沉稳的主角护住家人，身侧隐现微光异能/随身物资光影反差，周围众人震惊错愕，浓厚年代烟火气与逆天改命爽感大片",
                    "dramatic 1970s Chinese period drama contrast shot in rustic homestead alleyway, composed resourceful young hero protecting family amidst subtle shimmering golden aura of hidden supplies, stunned onlookers, nostalgic warm-amber and cool-slate cinema lighting, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "冬日风雪中的老旧土坯房与温暖灯火窗口特写，年轻主角神情冷峻决绝转身迎接新命运，背后时代标语墙与炊烟升起，充满年代厚重感与草根崛起大片气魄",
                    "cinematic winter twilight portrait outside rustic 1970s Chinese village home, gritty resolute young hero turning toward hopeful lantern glow inside window while snow falls past weathered vintage courtyard walls, evocative retro cinematography, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 0. 灾年 / 荒年 / 逃荒 / 种田 / 穿越养家
        if any(k in match_src for k in ["灾年", "荒年", "逃荒", "饥荒", "屯粮", "囤货", "养全家", "种田", "致富"]):
            genre = "古装宫廷"
            variants = [
                (
                    "漫天黄沙旱裂荒原与满仓金灿粮仓的强烈视觉对撞，目光坚毅的主角护在家人身前，身侧微光空间泛起金色涟漪涌现源源不断粮食物资，周围众人目瞪口呆，绝境养家与逆天翻盘电影质感",
                    "cinematic epic drama poster shot, dramatic contrast between parched desolate famine village and glowing golden abundance of stored grain harvests, resourceful determined protagonist protecting family with shimmering golden aura revealing overflowing supplies, stunned onlookers, warm sunbeams piercing storm clouds, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no watermark"
                ),
                (
                    "风雪破败村落门前，沉稳自信的主角打开沉重木仓门，耀眼暖金光倾泻而出照亮满满粮食肉蔬与家人惊喜笑脸，门外势利亲戚眼红震惊却被挡在界外，温暖治愈又极致解气的逆袭大片",
                    "dramatic contrast cinematography at snowy homestead courtyard, composed young protagonist opening heavy wooden storehouse doors bathed in radiant warm golden light revealing plentiful feasts for relieved joyful family, envious scheming relatives staring shocked outside in cold blue twilight, emotional triumph, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "暮色古道荒年逆境特写，主角虽衣衫朴素却目光炯炯从容转身，身后车水马龙与灯火温暖的小院象征从贫苦饥荒步步打造盛世家业，史诗电影光影",
                    "cinematic heroic portrait along misty ancient village road at dusk, resilient young protagonist carrying provisions with calm resolute expression, glowing lantern-lit prosperous family courtyard rising behind barren landscape, hopeful dramatic cinematography, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 1. 太奶奶 / 老祖宗 / 辈分年龄反差 (对标《十八岁太奶奶驾到，重整家族荣耀》)
        if any(k in match_src for k in ["太奶奶", "老祖宗", "太姥姥", "辈分", "老夫人", "家族荣耀"]):
            genre = "都市豪门"
            variants = [
                (
                    "华丽奢华的顶级豪门中堂大厅，清冷绝美的十八岁少女太奶奶端坐家族太师椅C位，身披华服凤钗，周围数十位身穿昂贵西装的中年商界巨鳄子孙恭敬躬身低头敬畏，水晶吊灯万道金光，极致辈分年龄反差与威严气场，电影级大片质感",
                    "cinematic movie poster shot, gorgeous elegant 18-year-old young female great-grandmother matriarch sitting proudly on central grand luxurious family throne, prominent middle-aged billionaire descendants in sharp suits bowing respectfully around her, opulent modern palace hall with golden chandelier lighting, breathtaking generational contrast, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no watermark"
                ),
                (
                    "高耸入云的亿万豪门庄园红毯阶梯，少女模样的太奶奶手执传世翡翠玉杖缓缓步入家族晚宴，两侧全副武装的家族保镖与各房掌权大佬齐刷刷弯腰行大礼，逆光金辉笼罩少女清贵凌厉的侧颜，震慑全场的女帝降临气场",
                    "cinematic movie poster shot, majestic marble grand staircase in a luxury billionaire estate, regal 18-year-old youthful female matriarch holding emerald jade scepter descending gracefully, powerful aristocratic elders and bodyguards bowing in awe on both sides, dramatic golden rim backlight, epic dramatic authority, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "豪门百年议事大厅特写对峙，面容稚嫩绝尘的十八岁太奶奶单手扣住家族印信茶杯，眼眸微眯压迫感十足，对面企图夺权的长孙辈高管冷汗涔涔神色慌张，暖金暗调高级光影构图，极具爆点张力",
                    "cinematic closeup duel composition in opulent dark wood boardroom, poised ethereally beautiful 18-year-old female ancestor calmly holding family seal cup with piercing commanding gaze, nervous scheming wealthy heirs sweating across table, moody chiaroscuro golden lighting, high drama film still, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 2. 预言家 / 伪人 / 规则怪谈 / 末日惊悚 (对标《伪人降临！我是全场唯一预言家》)
        if any(k in match_src for k in ["预言家", "伪人", "怪谈", "末日", "丧尸", "深渊", "诡异", "异变", "惊悚"]):
            genre = "现代悬疑"
            variants = [
                (
                    "暴雨如注的深夜末日都会废墟，唯一预言家主角眼眸泛着摄人心魄的神秘流光金瞳，冷峻立于积水街头，身旁阴影中无数拟态伪人暗中窥视，雨丝划过冷色霓虹倒影，极致悬疑绝境与智谋洞察压迫感，好莱坞科幻惊悚电影质感",
                    "cinematic movie poster shot, dystopian rain-soaked dark metropolis at night, charismatic young psychic prophet with glowing mystical golden eyes standing composed amidst eerie shadowy imposter figures lurking in neon reflections, intense psychological thrill, cyan and magenta volumetric lighting, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no watermark"
                ),
                (
                    "闪烁诡异红光的封闭末日避难所大厅，全场惊慌失措的幸存者围聚中间，唯一清醒的预言家青年指尖悬浮旋转神秘预言星盘，身后防爆玻璃倒映出潜伏在人群中的扭曲伪人暗影，紧张到极点的生死博弈瞬间",
                    "cinematic thriller poster shot, flickering red emergency lights inside locked bunker shelter, sharp-eyed young prophet protagonist holding glowing holographic oracle compass amid panicked crowd, reflection on shattered glass revealing monstrous shadowy mimics hiding among humans, extreme claustrophobic suspense, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "高饱和冷青暗黑末日天台视角，预言家主角风衣翻飞俯瞰下方被迷雾吞噬的伪人都市，半张脸被全息数据预警红光映亮，神情冷静决绝如救世神明，充满末日秩序重构与绝地翻盘的高燃科幻张力",
                    "cinematic wide angle rooftop overlook above fog-shrouded ruined cyberpunk city, lone visionary protagonist in dark trench coat looking down, half face illuminated by crimson warning holograms, calm godlike resolve before apocalypse, dramatic atmospheric mist, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 3. 保姆 / 亲妈 / 沙雕搞笑 / 豪门轻喜 (对标《王妈在顾家当保姆后全家只会搞笑了》《人前小保姆，人后是亲妈》)
        if any(k in match_src for k in ["保姆", "亲妈", "搞笑", "管家", "女仆", "沙雕", "整顿豪门"]):
            genre = "现代甜宠"
            variants = [
                (
                    "顶级豪门奢华大厅，身穿干练围裙的女主一脸生无可恋悠闲喝着咖啡，身后豪门千亿霸总与少爷千金们手忙脚乱搞笑讨好、献殷勤递茶，爆笑沙雕反差名场面，明亮温暖的高级电影光影，充满轻喜剧张力",
                    "cinematic movie poster shot, ultra-luxury modern penthouse living room, witty charming housemaid with hilarious deadpan expression sipping coffee, handsome elite billionaire CEO and wealthy heirs comically scrambling to please her in background, warm vibrant cinematic lighting, blockbuster comedy feel, 8k resolution, photorealistic, 16:9 widescreen, no watermark"
                ),
                (
                    "奢华大理石长餐桌喜剧现场，身穿优雅居家保姆装却气质凌驾全场的飒爽女主淡定叉腰吐槽，豪门霸总少爷排队捧着黑卡与甜品低头认错求原谅，夸张反差与浓郁喜剧色彩大片质感",
                    "cinematic comedy poster composition, lavish marble dining hall, fierce sassy maid standing nonchalantly at center while wealthy aristocratic boss and spoiled heirs line up comically offering black credit cards and desserts to appease her, bright high-key film lighting, expressive comedic energy, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "温暖日光落地窗豪宅客厅，人前温柔小保姆其实暗藏惊天亲妈身份对峙现场，女主抱臂微笑深藏不露，眼前霸总父子瞳孔地震满脸震惊感动，温馨与反转悬念并存的电影级质感",
                    "cinematic emotional twist scene in sunlit luxury villa, gentle graceful nanny hiding secret powerful mother identity, poised smiling knowingly while shocked billionaire father and child stare in disbelief and realization, soft warm golden sunlight, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 4. 高考 / 状元 / 分数 / 寒门逆袭平步青云 (对标《我靠704分平步青云》)
        if any(k in match_src for k in ["704分", "高考", "学霸", "状元", "金榜", "平步青云", "仕途", "满分"]):
            genre = "都市豪门"
            variants = [
                (
                    "金碧辉煌的朝堂/庆功宴会大厅，手握逆天高分金榜的坚毅年轻主角傲立全场焦点，四周傲慢权贵大佬面如死灰惊骇失色，晨曦破晓万丈光芒穿透落地窗洒在主角身上，寒门逆袭平步青云的豪情万丈，极度震撼电影质感",
                    "cinematic movie poster shot, grand ceremonial banquet hall, handsome confident young prodigy holding high-score honor scroll standing as center of attention, arrogant elite aristocrats gasping in shock and defeat, morning golden sunbeams piercing through glass facade, triumphant underdog vindication, 8k resolution, cinematic lighting, 16:9 widescreen, no watermark"
                ),
                (
                    "名校校门与红色喜报大屏之下，意气风发的寒门逆袭学霸背光矗立，身边一众顶尖名流教授与大佬主动伸手邀请礼遇，往日嘲讽的富二代在后方羞愧低头，万丈金光与极强成就感逆袭大片",
                    "cinematic triumph poster shot, prestigious university plaza under dazzling golden sunrays and celebration confetti, proud humble top-scoring young scholar welcomed warmly by eminent executives and deans while snobbish rivals slump in shame behind, inspiring emotional victory, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "宏伟肃穆的高阶会议殿堂阶梯，衣着朴素却目光炯炯如炬的青年平步青云拾级而上，背后长廊映出从寒窗苦读到封侯拜相的荣耀光影，震撼人心的大国青年逆袭电影画面",
                    "dramatic symbolic ascent composition, determined brilliant young man striding confidently up grand illuminated stone steps of authority hall, radiant light trailing upward, inspiring epic triumph cinematography, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 5. 二婚 / 前夫 / 破防 / 离婚蜕变 (对标《二婚嫁对人，前夫悔破防》)
        if any(k in match_src for k in ["二婚", "前夫", "破防", "离婚", "打脸", "追妻", "火葬场", "悔不当初"]):
            genre = "都市豪门"
            variants = [
                (
                    "璀璨星光闪耀的千亿豪门世纪婚宴，华服曳地、明艳动人的女主与身形挺拔的神秘新财阀总裁深情相挽惊艳全场，前夫在角落阴影中狼狈落魄、失声痛哭破防，高奢香槟光影与极致解气电影反差感",
                    "cinematic movie poster shot, dazzling high-society grand wedding gala, breathtakingly gorgeous heroine in haute couture gown holding hands with tall handsome billionaire in tuxedo, regretful ex-husband sobbing in agony from dark corner shadows, luxury bokeh lights and emotional triumph, 8k resolution, photorealistic, 16:9 widescreen, no watermark"
                ),
                (
                    "暴雨中的高奢别墅大门外对比构图：门内暖灯下女主戴着鸽子蛋钻戒在顶级男神护花下明媚绽放笑靥，门外冷雨里跪地挽留的前夫浑身湿透痛悔绝望，冰火两重天极致打脸爽感电影画面",
                    "dramatic split contrast cinematography, glamorous glowing heroine smiling happily under warm golden mansion lights next to protective tall billionaire fiancé, while desperate drenched ex-husband kneels broken-hearted in cold blue rain outside gate, intense emotional contrast, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "高级珠宝秀场红毯C位特写，完成华丽蜕变的女王风女主手持香槟杯自信回眸，眼神冷艳高傲，远处曾背叛他的前夫失神跌坐台阶满眼追悔，高级时尚电影大片构图",
                    "cinematic glamour fashion gala portrait, radiant empowered heroine in sparkling evening gown looking back over shoulder with cold triumphant confidence holding champagne glass, shattered ex-lover collapsing in shock afar, luxurious cinematic bokeh, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 6. 霍总 / 顾总 / 总裁 / 沉沦 / 心动 / 禁欲霸总 (对标《一念沉沦，霍总心动了》)
        if any(k in match_src for k in ["霍总", "顾总", "傅总", "陆总", "沈总", "厉总", "总裁", "沉沦", "心动", "禁欲", "娇妻", "替身"]):
            genre = "现代甜宠"
            variants = [
                (
                    "俯瞰城市万家灯火的奢华顶层落地窗前，冷酷禁欲的千亿总裁目光灼热失控、深情凝视怀中美艳倔强的女主，两人呼吸可闻指尖缠绕，暖金与幽蓝光晕交织，极致浪漫拉扯与荷尔蒙张力，高级电影大片质感",
                    "cinematic movie poster shot, luxury skyscraper penthouse overlooking glittering night city skyline, intensely handsome charismatic billionaire CEO intimately gazing at gorgeous elegant heroine in his arms, breathtaking romantic tension and chemistry, warm golden amber ambient glow, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no watermark"
                ),
                (
                    "私密奢华复古酒吧卡座光影，西装革履矜贵克制的总裁扯松领带，单手轻挑起美艳女主的下颌深情逼近，酒杯微光在冷艳与深情间流动，极度撩人心弦的高级甜虐拉扯氛围",
                    "intimate romantic movie still in luxury dimly lit lounge, impossibly handsome billionaire in black suit loosening tie gently leaning close to captivating beautiful woman, glowing amber glass reflections, magnetic romantic attraction and desire, shallow depth of field, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "午夜私家游艇甲板海风微醺，高冷总裁脱下黑色大衣披在星光下回眸浅笑的女主肩头，海面映着璀璨都会霓虹灯海，霸道温柔只给一人的极致心动名场面",
                    "romantic luxury yacht deck at midnight overlooking illuminated skyline harbor, charismatic billionaire draping coat gently over shoulders of radiant smiling woman under starlight, dreamy warm reflections on water, pure cinematic romance, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 7. 小镇 / 异梦 / 同床 / 悬疑 / 密事 (对标《小镇是非之同床异梦》)
        if any(k in match_src for k in ["小镇", "异梦", "同床", "是非", "密事", "迷案", "命案", "追凶"]):
            genre = "现代悬疑"
            variants = [
                (
                    "细雨霏霏的江南老街深巷古宅，昏黄摇曳的油灯下同床异梦的两人眼神各怀心事、暗藏锋芒，斑驳窗棂上映出神秘窥视的黑影，冷峻清幽的青石板积水与暗流涌动的秘密，悬疑电影级高压张力",
                    "cinematic movie poster shot, moody misty narrow ancient town alleyway at night, mysterious couple standing in dim amber lamp light with tense suspicious expressions hiding dark secrets, shadowy silhouette outside window pane, cinematic noir psychological suspense, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "潮湿阴冷的小镇老宅长桌两头，看似温情对饮实则暗藏杀机的夫妻，桌面镜面水渍倒映出截然不同的阴冷伪装面孔，悬疑惊悚心理暗战拉满，电影级悬案质感",
                    "psychological thriller poster composition, dimly lit vintage town dining room, estranged husband and wife sitting opposite ends masking hidden motives, mirror puddle reflecting sinister unspoken truths, eerie slate blue and dim gold chiaroscuro, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "午夜大雾弥漫的南方小镇码头路灯，女子紧攥旧信封仓皇回头张望，背后重重雾霭与积水中立着神秘剪影，流言是非笼罩的宿命悬疑大片",
                    "atmospheric noir thriller shot on foggy old southern town pier under lonely yellow streetlamp, anxious graceful woman clutching secret envelope glancing back in fear as dark mysterious silhouette emerges from thick river mist, intense cinematic tension, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 8. 首辅 / 娇娘 / 王妃 / 医妃 / 皇宫 (对标《首辅娇娘》)
        if any(k in match_src for k in ["首辅", "娇娘", "王妃", "医妃", "皇后", "陛下", "国风", "锦绣", "庶女", "嫡女", "冷宫", "摄政王"]):
            genre = "古装宫廷"
            variants = [
                (
                    "雕梁画栋的朱红深宫长廊黄昏，权倾朝野的冷峻首辅大人身披玄色鹤氅，一手执伞一手紧紧护住身旁娇俏灵动的美人娇妻，满天飞雪与宫灯摇曳，权谋杀伐与至死不渝深情守护，古风唯美绝伦电影质感",
                    "cinematic movie poster shot, ancient Chinese imperial palace corridor under twilight snowfall, powerful handsome young Grand Chancellor in embroidered dark robes holding umbrella protecting his beautiful sweet delicate wife, glowing red palace lanterns, epic historical drama aesthetics, 8k resolution, masterpiece, 16:9 widescreen, no watermark"
                ),
                (
                    "红墙飞雪落梅深院，冷面权臣首辅亲自为披着狐裘的绝美娇娘簪上凤钗，指尖温暖缠绵与远处肃杀朝堂风雪形成鲜明反差，东方古典绝恋剧集海报",
                    "exquisite ancient Chinese historical romance poster, snowy imperial plum blossom courtyard, charismatic cold-faced noble official gently placing golden hairpin for his stunning bride wrapped in white fur cloak, falling petals and palace snow, poetic cinematography, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "烛火通明的古风书房屏风前，位高权重的首辅紧握长剑与兵符护在娇妻身前，与暗中环伺的宫廷黑衣影卫无声博弈，浪漫宠妻与朝堂权谋完美融汇",
                    "dramatic historical intrigue frame, lantern-lit imperial study chamber, dignified high official shielding delicate beloved woman behind him while facing unseen palace assassins in candlelight shadows, golden silk embroidery details, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 9. 战神 / 修罗 / 龙王 / 兵王 / 归来 / 杀神
        if any(k in match_src for k in ["战神", "修罗", "龙王", "兵王", "归来", "无敌", "杀神", "统帅", "天王"]):
            genre = "战神修罗"
            variants = [
                (
                    "残阳如血的焦黑古战场残垣，王者归来的重铠战神手握森寒战刃傲立于废墟之巅，身后万千铁血战将旌旗猎猎躬身迎候，战火硝烟与金色霞光交融，铁血肃杀与天地唯我独尊的霸者气场，震撼电影大片",
                    "cinematic movie poster shot, dark apocalyptic battlefield under crimson twilight sky, formidable battle-hardened warrior king in black armor standing atop ancient ruins with glowing blade, thousands of elite soldiers kneeling in loyalty behind him, swirling smoke and golden rays, hyper-realistic, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "暴雨倾盆的黑夜城市广场，身着暗金战袍的退隐龙王一步步走向跪地颤抖的强敌，天际雷霆劈落映亮战神坚毅如刀削的冷峻面庞，一夫当关万夫莫开的无敌冲击力",
                    "epic urban warlord return scene in torrential night storm, invincible armored commander striding powerfully toward cowering enemies as lightning illuminates fierce scarred face, rain explosions and dark neon glare, blockbuster action thriller, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "赤焰火星漫天飞舞的战神回归特写，黑甲染血的统帅单手接住凌空飞剑，双眸如猛虎睁眼迸发金色神威，背后百万雄师钢铁洪流蓄势待发，极燃视觉炸裂构图",
                    "ultra-detailed battle hero closeup amidst flying glowing embers, stoic undefeated general in obsidian armor catching flying sword bare-handed with piercing golden eyes, vast steel army standing behind in dusty twilight, extreme power aura, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 10. 修仙 / 玄幻 / 仙尊 / 逆天 / 剑神 / 老魔
        if any(k in match_src for k in ["修仙", "神皇", "仙尊", "老魔", "长生", "九天", "逆天", "太古", "剑神", "宗门", "丹帝", "至尊"]):
            genre = "修仙玄幻"
            variants = [
                (
                    "云海翻涌的通天九霄剑峰之巅，白衣胜雪的绝世剑仙负手凌空，周身万柄金色神剑与混沌神雷轰鸣流转，俯瞰茫茫苍生，仙风道骨与超脱神魔的无敌气魄，东方仙侠宏大奇幻大片质感",
                    "cinematic movie poster shot, majestic celestial mountain floating above vast cloud sea, peerless handsome immortal swordsman in flowing white robes surrounded by thousands of golden glowing ethereal swords and divine lightning runes, sublime eastern xianxia fantasy masterpiece, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "暗紫色劫云滚滚的苍穹之下，太古神尊破关而出，脚踏太极八卦金阵，身后一尊万丈金身法相震碎虚空，万物臣服的逆天震撼仙侠奇观",
                    "colossal fantasy xianxia spectacle under swirling violet tribulation storm clouds, supreme immortal ascending atop glowing golden celestial rune array, giant radiant spirit avatar emerging behind, reality-shattering cosmic grandeur, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "幽暗仙魔裂谷交界，半神半魔的邪魅仙尊白发飘扬、衣袂翻飞，左掌凝聚纯净仙灵白莲，右掌燃起毁天灭地九幽冥火，正邪莫辨的顶级视觉反差",
                    "striking xianxia dualism portrait at abyssal chasm, silver-haired immortal overlord wielding pure luminous white lotus energy in one hand and raging dark crimson hellfire in the other, ethereal floating rocks and spiritual mist, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 11. 校园 / 青春 / 校草 / 同桌
        if any(k in match_src for k in ["校园", "青春", "校草", "校花", "同桌", "学长", "初恋"]):
            genre = "青春校园"
            variants = [
                (
                    "盛夏午后阳光斑驳的林荫走廊，白衬衫清俊少年与扎着马尾的明眸少女相视回眸，微风拂动发丝与飞扬裙摆，青春悸动与初恋纯净美感，日系胶片清新电影质感",
                    "cinematic movie poster shot, sun-dappled school hallway in golden summer afternoon, handsome high school youth and charming sweet female student looking at each other, breeze moving hair, nostalgic pure romance, beautiful cinematic aesthetic, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "落日橘子海般的学校天台栏杆边，少年单车旁微笑望着手中拿着冰镇汽水的少女，漫天晚霞染红白衣肩头，治愈唯美、洋溢青春荷尔蒙的电影感画面",
                    "golden hour rooftop romance scene against warm tangerine sunset sky, smiling teen boy leaning by bicycle gazing lovingly at radiant girl holding chilled soda bottle, gentle wind and lens flare, heartwarming youth drama, 8k resolution, 16:9 widescreen, no watermark"
                ),
                (
                    "细雨打湿窗户的自习室课桌旁，少年悄悄把伞倾斜遮向身旁专注看书的少女，光影柔和温暖如初见悸动，细腻动人的校园初恋大片",
                    "cozy rainy classroom window side view, thoughtful handsome student tilting umbrella gently over girl studying beside him, soft rain streaks illuminated by warm lamp glow, pure tender romance cinematography, 8k resolution, 16:9 widescreen, no watermark"
                )
            ]
            cn, en = variants[v]
            return _ret_match(genre, cn, en)

        # 12. 兜底自适应动态合成 (紧密围绕主标题与副标题看点生成多视角专属画面)
        genre = preferred_genre if preferred_genre in GENRE_PROMPTS else "都市豪门"
        sub_cn_clause = f"突出看点「{sub_clean}」造成的强烈戏剧反差，" if sub_clean else ""
        sub_en_clause = f", highlighting dramatic hook '{sub_clean}'" if sub_clean else ""
        fallback_variants = [
            (
                f"电影级核心高潮特写名场面，紧密围绕主标题《{t}》最具悬念与冲突的一幕构图，{sub_cn_clause}主角面容精致眼神凌厉决绝，强烈戏剧明暗光影切割空间，紧张窒息的反差爆点扑面而来，8k超清影视海报质感",
                f"cinematic movie poster shot, dramatic climax closeup inspired by title '{t}'{sub_en_clause}, charismatic captivating protagonist with intense piercing gaze, stark high-contrast chiaroscuro lighting, palpable emotional suspense and conflict, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no watermark"
            ),
            (
                f"宏大广角人物群像反差大片，围绕《{t}》主角孤身惊艳破局，{sub_cn_clause}四周众人神色或震惊或敬畏或嫉妒，顶光穿透重重迷雾精准打在主角身上，王者归来与命运逆转气场全开，电影级构图",
                f"epic cinematic wide angle confrontation inspired by title '{t}'{sub_en_clause}, commanding protagonist standing fearless amidst stunned amazed rivals in surrounding crowd, dramatic volumetric god rays shining directly upon hero, powerful destiny reversal, 8k resolution, 16:9 widescreen, no watermark"
            ),
            (
                f"极致氛围情绪流光电影海报，演绎《{t}》深层爱恨纠葛与高能反转时刻，{sub_cn_clause}暖金与深幽冷光激烈对撞渲染情绪顶点，发丝与衣袂微动细腻真实，好莱坞级质感大片",
                f"atmospheric emotional cinema still depicting intense turning point of title '{t}'{sub_en_clause}, colliding warm golden glow and deep cool shadows framing expressive leading characters, hyper-realistic skin texture and cinematic depth of field, 8k resolution, 16:9 widescreen, no watermark"
            )
        ]
        out_cn, out_en = fallback_variants[v]
        art_cn, art_en = cls._build_art_title_clauses(genre, t, sub_clean)
        return genre, f"{out_cn}；{art_cn}", f"{out_en}, {art_en}"


class AIService:
    _IMAGE_ONLY_MODEL_HINTS = (
        "dall-e", "flux", "sdxl", "stable-diffusion", "midjourney",
        "imagen", "kolors", "cogview", "wanx", "recraft", "ideogram",
        "seedream", "jimeng", "kling", "gpt-image",
    )
    _CHAT_MODEL_PREFERENCES = (
        "deepseek", "gpt-4o", "gpt-4", "glm", "qwen", "claude", "gemini", "gpt-3.5",
    )
    _discovered_chat_models: Dict[Tuple[str, str], str] = {}

    @staticmethod
    def load_settings() -> Dict[str, Any]:
        """加载 AI 引擎配置（优先从系统用户级持久化目录加载，确保升级/修改永不丢失）"""
        default_cfg = {
            "enabled": False,
            "provider": "custom",
            "api_key": "",
            "base_url": "https://api.openai.com/v1",
            "model": "dall-e-3",
            "prompt_style": "修仙玄幻"
        }
        return load_json_config("ai_settings.json", default_cfg)

    @staticmethod
    def save_settings(cfg: Dict[str, Any]) -> bool:
        """持久化保存 AI 引擎配置（双重保险写入系统用户级目录与本地 cache 目录）"""
        return save_json_config("ai_settings.json", cfg)

    @staticmethod
    def test_connection(api_key: str, base_url: str, model: str) -> Tuple[bool, str]:
        """测试 AI 服务连通性与 API Key 有效性"""
        if not api_key or not api_key.strip():
            return False, "❌ 请先填写 API Key！"
        
        base_url = base_url.strip().rstrip("/")
        headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json"
        }
        
        # 优先测试 models 列表或简短测试
        test_url = f"{base_url}/models"
        try:
            t0 = time.time()
            resp = requests.get(test_url, headers=headers, timeout=8)
            cost_ms = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                return True, f"✅ 连通成功！模型列表可用 (延迟: {cost_ms}ms)"
            elif resp.status_code == 401 or resp.status_code == 403:
                return False, f"❌ 认证失败: API Key 无效或过期 (HTTP {resp.status_code})"
        except Exception:
            pass

        # 兜底测试：发送单次超轻量生图或鉴权检测
        try:
            gen_url = f"{base_url}/images/generations"
            payload = {
                "model": model.strip(),
                "prompt": "test connection, cinematic movie shot",
                "n": 1
            }
            # 根据模型类型自适应尺寸参数
            if "flux" in model.lower():
                payload["image_size"] = "1024x576"
            elif "dall-e" in model.lower():
                payload["size"] = "1024x1024"
            else:
                payload["size"] = "1024x576"

            t0 = time.time()
            resp = requests.post(gen_url, headers=headers, json=payload, timeout=12)
            cost_ms = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                return True, f"✅ 连通成功！生图端点正常响应 (延迟: {cost_ms}ms)"
            else:
                err_msg = resp.text[:120]
                return False, f"⚠️ HTTP {resp.status_code}: {err_msg}"
        except Exception as e:
            return False, f"❌ 网络或接口异常: {e}"


    @classmethod
    def _is_image_only_model(cls, model_name: str) -> bool:
        low = (model_name or "").strip().lower()
        return any(h in low for h in cls._IMAGE_ONLY_MODEL_HINTS)

    @classmethod
    def _discover_chat_model(
        cls,
        base_url: str,
        headers: Dict[str, str],
        exclude_model: str = "",
    ) -> str:
        cache_key = (base_url, headers.get("Authorization", ""))
        cached = cls._discovered_chat_models.get(cache_key, "")
        if cached and cached != exclude_model:
            return cached

        try:
            resp = requests.get(f"{base_url}/models", headers=headers, timeout=5)
            if resp.status_code == 200:
                items = resp.json().get("data") or []
                candidates: List[str] = []
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    mid = (it.get("id") or "").strip()
                    if not mid or mid == exclude_model or cls._is_image_only_model(mid):
                        continue
                    modalities = it.get("modalities") or {}
                    out_mods = modalities.get("output") if isinstance(modalities, dict) else None
                    if isinstance(out_mods, list) and out_mods and "text" not in out_mods:
                        continue
                    candidates.append(mid)

                for pref in cls._CHAT_MODEL_PREFERENCES:
                    for mid in candidates:
                        if pref in mid.lower():
                            cls._discovered_chat_models[cache_key] = mid
                            return mid
                if candidates:
                    cls._discovered_chat_models[cache_key] = candidates[0]
                    return candidates[0]
        except Exception:
            pass
        return ""

    @classmethod
    def _resolve_chat_model(cls, cfg: Dict[str, Any], base_url: str, headers: Dict[str, str]) -> str:
        explicit_chat = (cfg.get("chat_model") or "").strip()
        if explicit_chat:
            return explicit_chat

        configured = (cfg.get("model") or "").strip()
        if configured and not cls._is_image_only_model(configured):
            return configured

        discovered = cls._discover_chat_model(base_url, headers, exclude_model=configured)
        if discovered:
            return discovered

        return "gpt-4o-mini" if ("openai" in base_url.lower() or "gpt" in base_url.lower()) else "gpt-3.5-turbo"

    @classmethod
    def _post_chat_completion(
        cls,
        cfg: Dict[str, Any],
        messages: List[Dict[str, str]],
        temperature: float = 0.8,
        max_tokens: int = 200,
        timeout: int = 15,
    ) -> Tuple[Optional[str], str]:
        """调用 OpenAI 兼容 /chat/completions，自动匹配配置模型并在 400/404 时尝试发现可用文本模型。"""
        api_key = (cfg.get("api_key") or "").strip()
        base_url = (cfg.get("base_url") or "").strip().rstrip("/")
        if not api_key or not base_url:
            return None, "未配置 API Key 或 Base URL"

        chat_url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        model_id = cls._resolve_chat_model(cfg, base_url, headers)
        payload = {
            "model": model_id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            resp = requests.post(chat_url, headers=headers, json=payload, timeout=timeout)
            if resp.status_code in (400, 404):
                alt_model = cls._discover_chat_model(base_url, headers, exclude_model=model_id)
                if alt_model and alt_model != model_id:
                    payload["model"] = alt_model
                    resp = requests.post(chat_url, headers=headers, json=payload, timeout=timeout)

            if resp.status_code != 200:
                detail = resp.text[:160].replace("\n", " ").strip()
                return None, f"HTTP {resp.status_code}: {detail}"

            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return None, "模型返回空结果"
            content = ((choices[0].get("message") or {}).get("content") or "").strip()
            if not content:
                return None, "模型返回内容为空"
            return content, ""
        except requests.exceptions.Timeout:
            return None, f"请求超时 ({timeout}s)"
        except Exception as e:
            return None, str(e)

    @staticmethod
    def _clean_subtitle_text(raw: str) -> str:
        cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw or "", flags=re.IGNORECASE).strip()
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip() and not ln.strip().lower().startswith("<think")]
        if not lines:
            return ""
        sub = lines[0]
        sub = re.sub(r"^(?:[-*•]+|\d+[.、)）])\s*", "", sub)
        sub = re.sub(r"^(?:副标题|看点副标题|subtitle)\s*[:：]\s*", "", sub, flags=re.IGNORECASE)
        sub = re.sub(r"^[《「『\"'【]+|[》」』\"'】]+$", "", sub).strip()
        return sub

    @classmethod
    def _resolve_plot_context(
        cls,
        drama_title: str,
        series_id: str = "",
        plot_intro: str = "",
        tags: Optional[List[str]] = None,
    ) -> Tuple[str, List[str], str]:
        """优先复用已有简介；缺失时联网从红果详情/搜索/网页简介获取真实剧情。"""
        intro = (plot_intro or "").strip()
        tag_list = [str(x).strip() for x in (tags or []) if str(x).strip()]
        if intro:
            return intro, tag_list, "cached"

        try:
            from engine.hongguo_api import fetch_drama_plot_online
            res = fetch_drama_plot_online(drama_title=drama_title, series_id=series_id, timeout=6)
            net_intro = (res.get("intro") or "").strip()
            net_tags = [str(x).strip() for x in (res.get("tags") or []) if str(x).strip()]
            merged_tags = list(dict.fromkeys(tag_list + net_tags))
            return net_intro, merged_tags, (res.get("source") or "")
        except Exception:
            return "", tag_list, ""

    @classmethod
    def generate_cover_subtitle_with_status(
        cls,
        drama_title: str,
        main_title: str = "",
        variant_idx: int = 0,
        allow_llm: bool = True,
        avoid_sub: str = "",
        series_id: str = "",
        plot_intro: str = "",
        tags: Optional[List[str]] = None,
    ) -> Tuple[str, bool, str]:
        """
        先联网获取剧集真实剧情简介，再由 AI 生成 6~14 字中文爆款看点副标题钩子，
        返回 (副标题, 是否由AI大模型生成, 失败原因)。
        """
        drama_title = (drama_title or "").strip()
        main_title = (main_title or "").strip()
        effective = main_title or drama_title or "短剧大片"

        cfg = cls.load_settings()
        api_key = (cfg.get("api_key") or "").strip()
        base_url = (cfg.get("base_url") or "").strip().rstrip("/")
        err_msg = ""
        resolved_intro = (plot_intro or "").strip()
        resolved_tags = list(tags or [])

        if allow_llm:
            resolved_intro, resolved_tags, _ = cls._resolve_plot_context(
                drama_title=drama_title or effective,
                series_id=series_id,
                plot_intro=resolved_intro,
                tags=resolved_tags,
            )

        if allow_llm and api_key and base_url:
            avoid_hint = f"\n不要与已有副标题重复：「{avoid_sub}」" if (avoid_sub or "").strip() else ""
            tags_line = f"\n题材标签：{' / '.join(resolved_tags)}" if resolved_tags else ""
            intro_line = (
                f"\n真实剧情简介：{resolved_intro}"
                if resolved_intro
                else "\n真实剧情简介：暂无（请紧扣剧名本身年代与设定提炼，勿强行套用无关玄幻词）"
            )
            messages = [
                {
                    "role": "system",
                    "content": (
                        "你是 YouTube 短剧/漫剧爆款封面文案策划总监。\n"
                        "请严格根据提供的【真实剧情简介】和剧名，提炼 1 句放在封面主标题旁的中文爆款看点钩子（6~14字，中间可用 · 或 ！ 分隔）。\n"
                        "硬性要求：\n"
                        "1. 必须紧扣真实剧情里的开局困境、人物冲突或核心金手指（例如「父亲刚下葬 · 觉醒空间救母」「开局天崩绝境 · 觉醒空间逆袭」），"
                        "严禁脱离剧情瞎编“吞万界”“神魔”“荒年开金仓”等无关套话；\n"
                        "2. 简短有力、带悬念或情绪冲击，确保手机端缩略图一眼看清；\n"
                        "3. 只返回副标题文本本身，不要书名号、引号、编号、解释或换行。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"封面主标题：《{effective}》\n"
                        f"关联原剧：《{drama_title or effective}》"
                        f"{tags_line}{intro_line}\n"
                        f"创意角度序号：{variant_idx}{avoid_hint}"
                    ),
                },
            ]
            raw, err_msg = cls._post_chat_completion(
                cfg,
                messages=messages,
                temperature=0.85 if variant_idx > 0 else 0.7,
                max_tokens=200,
                timeout=15,
            )
            if raw:
                sub = cls._clean_subtitle_text(raw)
                if 3 <= len(sub) <= 30:
                    return sub, True, ""
                err_msg = f"返回格式不符合长度要求({len(sub)}字)"

        fallback = DramaPromptSynthesizer.synthesize_subtitle(
            drama_title=drama_title,
            main_title=main_title,
            variant_idx=variant_idx,
            plot_intro=resolved_intro,
        )
        return fallback, False, err_msg

    @classmethod
    def generate_cover_subtitle(
        cls,
        drama_title: str,
        main_title: str = "",
        variant_idx: int = 0,
        allow_llm: bool = True,
        series_id: str = "",
        plot_intro: str = "",
        tags: Optional[List[str]] = None,
    ) -> str:
        """
        根据短剧/主标题（联网参考真实剧情简介），生成一条 6~14 字中文爆款看点副标题。
        """
        sub, _, _ = cls.generate_cover_subtitle_with_status(
            drama_title=drama_title,
            main_title=main_title,
            variant_idx=variant_idx,
            allow_llm=allow_llm,
            series_id=series_id,
            plot_intro=plot_intro,
            tags=tags,
        )
        return sub

    @classmethod
    def generate_drama_cover_plan(
        cls,
        drama_title: str,
        preferred_genre: str = "",
        variant_idx: int = 0,
        main_title: str = "",
        sub_title: str = "",
        allow_llm: bool = True,
        auto_sub: bool = False,
        series_id: str = "",
        plot_intro: str = "",
        tags: Optional[List[str]] = None,
    ) -> Dict[str, str]:
        """
        一体化生成封面企划方案：先联网获取真实剧情简介，再生成适配氛围基调、AI 副标题与 3D 艺术字封面提示词。
        """
        drama_title = (drama_title or "").strip()
        main_title = (main_title or "").strip()
        sub_title = (sub_title or "").strip()
        effective_title = main_title or drama_title or "短剧大片"

        resolved_intro = (plot_intro or "").strip()
        resolved_tags = list(tags or [])
        if allow_llm:
            resolved_intro, resolved_tags, _ = cls._resolve_plot_context(
                drama_title=drama_title or effective_title,
                series_id=series_id,
                plot_intro=resolved_intro,
                tags=resolved_tags,
            )

        if auto_sub or not sub_title:
            local_sub = DramaPromptSynthesizer.synthesize_subtitle(
                drama_title=drama_title or effective_title,
                main_title=main_title,
                variant_idx=variant_idx,
                plot_intro=resolved_intro,
            )
        else:
            local_sub = sub_title

        cfg = cls.load_settings()
        api_key = (cfg.get("api_key") or "").strip()
        base_url = (cfg.get("base_url") or "").strip().rstrip("/")
        if allow_llm and api_key and base_url:
            try:
                system_prompt = (
                    "你是一位精通出海短剧爆款封面视觉与电影标题艺术字设计的创意总监。\n"
                    "请严格根据提供的【真实剧情简介】、封面【主标题】和【副标题】，设计既贴合真实剧情时代背景与核心冲突、又详细刻画【主副标题3D立体艺术字/书法烫金/金属浮雕字体排版质感】的 16:9 海报提示词。\n"
                    "请严格只返回 JSON 格式：\n"
                    "{\"genre\": \"氛围基调(古装宫廷/修仙玄幻/都市豪门/战神修罗/青春校园/现代悬疑/现代甜宠/年代怀旧之一)\", "
                    "\"sub_title\": \"6~14字紧扣真实剧情的中文爆款看点钩子(若用户已提供则沿用或微润色，中间可用·分隔，勿脱离剧情瞎编)\", "
                    "\"cn_prompt\": \"110~150字纯中文描述：包含真实剧情时代场景人物张力+主副标题3D立体烫金/书法艺术字形态、材质、描边与光影排版\", "
                    "\"en_prompt\": \"纯英文8K高清16:9影视海报Prompt，包含场景描写与bold 3D embossed metallic/calligraphic artistic movie-poster title typography rendering the title text, glowing rim highlights, clean dark outline, cinematic lighting, photorealistic, 16:9 widescreen, no watermark\"}"
                )
                tags_line = f"\n题材标签：{' / '.join(resolved_tags)}" if resolved_tags else ""
                intro_line = f"\n真实剧情简介：{resolved_intro}" if resolved_intro else ""
                user_msg = (
                    f"封面主标题：《{effective_title}》\n"
                    f"封面副标题：{'请AI依据真实剧情创作6~14字中文爆款看点钩子' if (auto_sub or not sub_title) else sub_title}\n"
                    f"关联原剧：《{drama_title or effective_title}》"
                    f"{tags_line}{intro_line}\n"
                    f"创意角度序号：{variant_idx}"
                )
                content, _ = cls._post_chat_completion(
                    cfg,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_msg},
                    ],
                    temperature=0.85 if variant_idx > 0 else 0.75,
                    max_tokens=700,
                    timeout=20,
                )
                if content:
                    json_str = re.sub(r"<think>[\s\S]*?</think>", "", content, flags=re.IGNORECASE).strip()
                    if "```json" in json_str:
                        json_str = json_str.split("```json")[1].split("```")[0].strip()
                    elif "```" in json_str:
                        json_str = json_str.split("```")[1].split("```")[0].strip()
                    parsed = json.loads(json_str)
                    g = parsed.get("genre", preferred_genre or "都市豪门")
                    gen_sub = cls._clean_subtitle_text(parsed.get("sub_title") or "")
                    cn = (parsed.get("cn_prompt") or "").strip()
                    en = (parsed.get("en_prompt") or "").strip()
                    if cn:
                        return {
                            "genre": g,
                            "sub_title": (gen_sub if (auto_sub or not sub_title) and gen_sub else local_sub),
                            "cn_prompt": cn,
                            "en_prompt": en,
                        }
            except Exception:
                pass

        chosen_sub = local_sub
        g, cn, en = DramaPromptSynthesizer.synthesize_prompt(
            drama_title=drama_title or effective_title,
            preferred_genre=preferred_genre,
            variant_idx=variant_idx,
            main_title=main_title,
            sub_title=chosen_sub,
        )
        return {
            "genre": g,
            "sub_title": chosen_sub,
            "cn_prompt": cn,
            "en_prompt": en,
        }

    @classmethod
    def generate_drama_cover_prompt(
        cls,
        drama_title: str,
        preferred_genre: str = "",
        variant_idx: int = 0,
        main_title: str = "",
        sub_title: str = "",
        allow_llm: bool = True,
        series_id: str = "",
        plot_intro: str = "",
        tags: Optional[List[str]] = None,
    ) -> Tuple[str, str, str]:
        """向后兼容封装：返回 (genre, cn_prompt, en_prompt)"""
        plan = cls.generate_drama_cover_plan(
            drama_title=drama_title,
            preferred_genre=preferred_genre,
            variant_idx=variant_idx,
            main_title=main_title,
            sub_title=sub_title,
            allow_llm=allow_llm,
            auto_sub=False,
            series_id=series_id,
            plot_intro=plot_intro,
            tags=tags,
        )
        return plan["genre"], plan["cn_prompt"], plan["en_prompt"]

    @classmethod
    def build_full_prompt(
        cls,
        drama_title: str = "",
        style_genre: str = "修仙玄幻",
        custom_prompt: str = "",
        main_title: str = "",
        sub_title: str = "",
        en_prompt_hint: str = "",
    ) -> Tuple[str, str]:
        """
        生成标准高定 AI 封面生图英文提示词 (正向 Prompt + 负向 Prompt)
        保留 3D 艺术字标题渲染指示，仅排除杂乱水印与错乱模糊字体。
        """
        _, _, syn_en = DramaPromptSynthesizer.synthesize_prompt(
            drama_title=drama_title,
            preferred_genre=style_genre,
            main_title=main_title,
            sub_title=sub_title,
        )
        en_seed = (en_prompt_hint or "").strip() or syn_en or GENRE_PROMPTS.get(style_genre, "")

        raw_custom = (custom_prompt or "").strip()
        if raw_custom:
            en_word_count = len(re.findall(r"[A-Za-z]{3,}", raw_custom))
            if en_word_count >= 5:
                pos_prompt = raw_custom
            elif en_seed:
                pos_prompt = f"{raw_custom}, {en_seed}"
            else:
                pos_prompt = raw_custom
        else:
            pos_prompt = en_seed

        # 补全 16:9 影视海报画质与 3D 艺术字关键标签 (不禁用艺术字排版)
        tags = [
            "16:9 widescreen composition",
            "8k resolution",
            "cinematic volumetric lighting",
            "photorealistic masterpiece",
            "dramatic movie poster artistic title typography",
            "no watermark",
            "no logo"
        ]
        for t in tags:
            if t.lower() not in pos_prompt.lower():
                pos_prompt += f", {t}"

        neg_prompt = (
            "blurry typography, misspelled garbled letters, watermark, logo, signature, low quality, worst quality, "
            "distorted eyes, deformed face, extra limbs, bad anatomy, out of frame, "
            "jpeg artifacts"
        )
        return pos_prompt, neg_prompt

    @classmethod
    def generate_16_9_background(
        cls,
        drama_title: str = "",
        style_genre: str = "修仙玄幻",
        custom_prompt: str = "",
        main_title: str = "",
        sub_title: str = "",
        en_prompt_hint: str = "",
    ) -> Tuple[bool, str, Optional[Image.Image]]:
        """
        调用 AI 直出 16:9 完整封面图（包含主角人物与电影级场景），专为 YouTube 头部爆款短剧打造
        """
        cfg = cls.load_settings()
        api_key = cfg.get("api_key", "").strip()
        base_url = cfg.get("base_url", "").strip().rstrip("/")
        model = cfg.get("model", "").strip() or "dall-e-3"

        if not api_key:
            return False, "未配置 AI API Key，请在【设置】中配置！", None

        # 构建高定 16:9 提示词（含标题设置驱动的人物与环境）
        full_prompt, _ = cls.build_full_prompt(
            drama_title=drama_title,
            style_genre=style_genre,
            custom_prompt=custom_prompt,
            main_title=main_title,
            sub_title=sub_title,
            en_prompt_hint=en_prompt_hint,
        )

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }

        # 优先选择 16:9 比例 (1024x576 或 1792x1024)
        is_dalle3 = "dall-e-3" in model.lower()
        target_size = "1792x1024" if is_dalle3 else "1024x576"

        payload = {
            "model": model,
            "prompt": full_prompt,
            "n": 1,
            "size": target_size,
            "image_size": target_size
        }

        gen_url = f"{base_url}/images/generations"
        try:
            resp = requests.post(gen_url, headers=headers, json=payload, timeout=60)
            if resp.status_code != 200:
                err_detail = resp.text[:200]
                return False, f"AI 接口返回错误 (HTTP {resp.status_code}): {err_detail}", None

            data = resp.json()
            image_url = ""
            b64_data = ""

            if "data" in data and len(data["data"]) > 0:
                item = data["data"][0]
                if "url" in item and item["url"]:
                    image_url = item["url"]
                elif "b64_json" in item and item["b64_json"]:
                    b64_data = item["b64_json"]
            elif "images" in data and len(data["images"]) > 0:
                im_item = data["images"][0]
                if isinstance(im_item, str):
                    if im_item.startswith("http"):
                        image_url = im_item
                    else:
                        b64_data = im_item
                elif isinstance(im_item, dict):
                    image_url = im_item.get("url", "")
                    b64_data = im_item.get("b64_json", "")

            img = None
            if image_url:
                img_resp = requests.get(image_url, timeout=30)
                if img_resp.status_code == 200:
                    img = Image.open(io.BytesIO(img_resp.content)).convert("RGBA")
            elif b64_data:
                import base64
                img_bytes = base64.b64decode(b64_data)
                img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")

            if img is None:
                return False, "未能从 AI 服务解析出有效图像数据", None

            # 统一自适应规范至 1280x720 超清爆款画幅
            if img.size != (1280, 720):
                c_w, c_h = img.size
                scale = max(1280 / c_w, 720 / c_h)
                nw, nh = int(c_w * scale), int(c_h * scale)
                img_res = img.resize((nw, nh), Image.Resampling.LANCZOS)
                left = (nw - 1280) // 2
                top = (nh - 720) // 2
                img = img_res.crop((left, top, left + 1280, top + 720))

            # 缓存生成的背景图
            os.makedirs(AI_CACHE_DIR, exist_ok=True)
            safe_title = "".join(c for c in drama_title if c.isalnum() or c in ("-", "_")).strip() or "cover"
            cache_name = f"{safe_title}_{int(time.time())}.png"
            cache_p = os.path.join(AI_CACHE_DIR, cache_name)
            img.save(cache_p, "PNG")

            return True, f"成功生成 16:9 完整封面图并缓存至 {cache_name}", img
        except requests.exceptions.Timeout:
            return False, "请求 AI 服务超时（60s），请检查网络代理或更换轻量生图模型", None
        except Exception as e:
            return False, f"生成异常: {e}", None
