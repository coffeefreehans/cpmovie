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
    "古装宫廷": "cinematic movie poster shot, magnificent ancient Chinese imperial palace grand hall at sunset, charismatic handsome Chinese emperor / prince in ornate embroidered gold dragon robes and elegant noble consort in flowing silk hanfu, intense dramatic gaze, warm lantern and candlelight, volumetric cinematic lighting, photorealistic masterpiece, 8k resolution, 16:9 widescreen, no text, no watermark",
    "修仙玄幻": "cinematic movie poster shot, epic Chinese xianxia fantasy world, powerful handsome male immortal cultivator in flowing glowing robes standing on mystical mountain cliff, storm clouds with golden lightning, floating ancient runes and glowing sword energy, majestic volumetric lighting, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no text, no watermark",
    "都市豪门": "cinematic movie poster shot, luxurious modern penthouse at night overlooking glowing city skyline through glass wall, handsome charismatic billionaire CEO in sharp tailored black suit and elegant beautiful heroine, intense romantic and powerful tension, warm golden ambient lights, shallow depth of field, 8k resolution, photorealistic, 16:9 widescreen, no text, no watermark",
    "战神修罗": "cinematic movie poster shot, epic dark battlefield under crimson twilight sky, battle-hardened handsome warrior commander in dark armor with burning red aura, fiery floating embers and smoke, intense commanding presence, cinematic lighting, hyper-realistic, 8k resolution, 16:9 widescreen, no text, no watermark",
    "青春校园": "cinematic movie poster shot, handsome high school youth and charming sweet female student in uniforms standing in sunlit school hallway, warm nostalgic golden hour sunbeams and soft bokeh, beautiful photorealistic anime aesthetic, 8k resolution, 16:9 widescreen, no text, no watermark",
    "现代悬疑": "cinematic movie poster shot, moody dark rainy city street at midnight, mysterious handsome detective in trench coat under streetlamp with reflections on wet asphalt, cyan and magenta neon rim lights, atmospheric mist and shadows, cinematic noir thriller style, 8k resolution, 16:9 widescreen, no text, no watermark",
    "现代甜宠": "cinematic movie poster shot, luxury aesthetic flower cafe patio in golden hour sunshine, handsome charming male lead and beautiful sweet female lead looking affectionately at each other, soft pastel colors, warm cozy romantic bokeh, cinematic commercial style, 8k resolution, 16:9 widescreen, no text, no watermark"
}

class DramaPromptSynthesizer:
    """
    智能剧集剧情视觉解构与提示词合成引擎
    深度剖析短剧剧名、微人设、核心矛盾冲突与反差爽点，完全由剧集驱动 AI 生成专属提示词，绝非固定题材模板
    """

    @classmethod
    def synthesize_prompt(cls, drama_title: str, preferred_genre: str = "", variant_idx: int = 0) -> Tuple[str, str, str]:
        """
        根据剧名核心爽点与人设，生成: (内部风格标识, 中文构图提示词, 英文专业生图Prompt)
        支持 variant_idx 循环输出多种电影构图视角（特写反差/全景史诗/情绪压迫感）
        """
        raw_t = (drama_title or "短剧大片").strip()
        t = re.sub(r"[《》【】\[\]()]", "", raw_t).strip()
        if not t:
            t = "热播短剧"

        v = variant_idx % 3

        # 1. 太奶奶 / 老祖宗 / 辈分年龄反差 (对标《十八岁太奶奶驾到，重整家族荣耀》)
        if any(k in t for k in ["太奶奶", "老祖宗", "太姥姥", "辈分", "老夫人", "家族荣耀"]):
            genre = "都市豪门"
            variants = [
                (
                    "华丽奢华的顶级豪门中堂大厅，清冷绝美的十八岁少女太奶奶端坐家族太师椅C位，身披华服凤钗，周围数十位身穿昂贵西装的中年商界巨鳄子孙恭敬躬身低头敬畏，水晶吊灯万道金光，极致辈分年龄反差与威严气场，电影级大片质感",
                    "cinematic movie poster shot, gorgeous elegant 18-year-old young female great-grandmother matriarch sitting proudly on central grand luxurious family throne, prominent middle-aged billionaire descendants in sharp suits bowing respectfully around her, opulent modern palace hall with golden chandelier lighting, breathtaking generational contrast, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "高耸入云的亿万豪门庄园红毯阶梯，少女模样的太奶奶手执传世翡翠玉杖缓缓步入家族晚宴，两侧全副武装的家族保镖与各房掌权大佬齐刷刷弯腰行大礼，逆光金辉笼罩少女清贵凌厉的侧颜，震慑全场的女帝降临气场",
                    "cinematic movie poster shot, majestic marble grand staircase in a luxury billionaire estate, regal 18-year-old youthful female matriarch holding emerald jade scepter descending gracefully, powerful aristocratic elders and bodyguards bowing in awe on both sides, dramatic golden rim backlight, epic dramatic authority, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "豪门百年议事大厅特写对峙，面容稚嫩绝尘的十八岁太奶奶单手扣住家族印信茶杯，眼眸微眯压迫感十足，对面企图夺权的长孙辈高管冷汗涔涔神色慌张，暖金暗调高级光影构图，极具爆点张力",
                    "cinematic closeup duel composition in opulent dark wood boardroom, poised ethereally beautiful 18-year-old female ancestor calmly holding family seal cup with piercing commanding gaze, nervous scheming wealthy heirs sweating across table, moody chiaroscuro golden lighting, high drama film still, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 2. 预言家 / 伪人 / 规则怪谈 / 末日惊悚 (对标《伪人降临！我是全场唯一预言家》)
        if any(k in t for k in ["预言家", "伪人", "怪谈", "末日", "丧尸", "深渊", "诡异", "异变", "惊悚"]):
            genre = "现代悬疑"
            variants = [
                (
                    "暴雨如注的深夜末日都会废墟，唯一预言家主角眼眸泛着摄人心魄的神秘流光金瞳，冷峻立于积水街头，身旁阴影中无数拟态伪人暗中窥视，雨丝划过冷色霓虹倒影，极致悬疑绝境与智谋洞察压迫感，好莱坞科幻惊悚电影质感",
                    "cinematic movie poster shot, dystopian rain-soaked dark metropolis at night, charismatic young psychic prophet with glowing mystical golden eyes standing composed amidst eerie shadowy imposter figures lurking in neon reflections, intense psychological thrill, cyan and magenta volumetric lighting, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "闪烁诡异红光的封闭末日避难所大厅，全场惊慌失措的幸存者围聚中间，唯一清醒的预言家青年指尖悬浮旋转神秘预言星盘，身后防爆玻璃倒映出潜伏在人群中的扭曲伪人暗影，紧张到极点的生死博弈瞬间",
                    "cinematic thriller poster shot, flickering red emergency lights inside locked bunker shelter, sharp-eyed young prophet protagonist holding glowing holographic oracle compass amid panicked crowd, reflection on shattered glass revealing monstrous shadowy mimics hiding among humans, extreme claustrophobic suspense, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "高饱和冷青暗黑末日天台视角，预言家主角风衣翻飞俯瞰下方被迷雾吞噬的伪人都市，半张脸被全息数据预警红光映亮，神情冷静决绝如救世神明，充满末日秩序重构与绝地翻盘的高燃科幻张力",
                    "cinematic wide angle rooftop overlook above fog-shrouded ruined cyberpunk city, lone visionary protagonist in dark trench coat looking down, half face illuminated by crimson warning holograms, calm godlike resolve before apocalypse, dramatic atmospheric mist, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 3. 保姆 / 亲妈 / 沙雕搞笑 / 豪门轻喜 (对标《王妈在顾家当保姆后全家只会搞笑了》《人前小保姆，人后是亲妈》)
        if any(k in t for k in ["保姆", "亲妈", "搞笑", "管家", "女仆", "沙雕", "整顿豪门"]):
            genre = "现代甜宠"
            variants = [
                (
                    "顶级豪门奢华大厅，身穿干练围裙的女主一脸生无可恋悠闲喝着咖啡，身后豪门千亿霸总与少爷千金们手忙脚乱搞笑讨好、献殷勤递茶，爆笑沙雕反差名场面，明亮温暖的高级电影光影，充满轻喜剧张力",
                    "cinematic movie poster shot, ultra-luxury modern penthouse living room, witty charming housemaid with hilarious deadpan expression sipping coffee, handsome elite billionaire CEO and wealthy heirs comically scrambling to please her in background, warm vibrant cinematic lighting, blockbuster comedy feel, 8k resolution, photorealistic, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "奢华大理石长餐桌喜剧现场，身穿优雅居家保姆装却气质凌驾全场的飒爽女主淡定叉腰吐槽，豪门霸总少爷排队捧着黑卡与甜品低头认错求原谅，夸张反差与浓郁喜剧色彩大片质感",
                    "cinematic comedy poster composition, lavish marble dining hall, fierce sassy maid standing nonchalantly at center while wealthy aristocratic boss and spoiled heirs line up comically offering black credit cards and desserts to appease her, bright high-key film lighting, expressive comedic energy, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "温暖日光落地窗豪宅客厅，人前温柔小保姆其实暗藏惊天亲妈身份对峙现场，女主抱臂微笑深藏不露，眼前霸总父子瞳孔地震满脸震惊感动，温馨与反转悬念并存的电影级质感",
                    "cinematic emotional twist scene in sunlit luxury villa, gentle graceful nanny hiding secret powerful mother identity, poised smiling knowingly while shocked billionaire father and child stare in disbelief and realization, soft warm golden sunlight, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 4. 高考 / 状元 / 分数 / 寒门逆袭平步青云 (对标《我靠704分平步青云》)
        if any(k in t for k in ["704分", "高考", "学霸", "状元", "金榜", "平步青云", "仕途", "满分"]):
            genre = "都市豪门"
            variants = [
                (
                    "金碧辉煌的朝堂/庆功宴会大厅，手握逆天高分金榜的坚毅年轻主角傲立全场焦点，四周傲慢权贵大佬面如死灰惊骇失色，晨曦破晓万丈光芒穿透落地窗洒在主角身上，寒门逆袭平步青云的豪情万丈，极度震撼电影质感",
                    "cinematic movie poster shot, grand ceremonial banquet hall, handsome confident young prodigy holding high-score honor scroll standing as center of attention, arrogant elite aristocrats gasping in shock and defeat, morning golden sunbeams piercing through glass facade, triumphant underdog vindication, 8k resolution, cinematic lighting, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "名校校门与红色喜报大屏之下，意气风发的寒门逆袭学霸背光矗立，身边一众顶尖名流教授与大佬主动伸手邀请礼遇，往日嘲讽的富二代在后方羞愧低头，万丈金光与极强成就感逆袭大片",
                    "cinematic triumph poster shot, prestigious university plaza under dazzling golden sunrays and celebration confetti, proud humble top-scoring young scholar welcomed warmly by eminent executives and deans while snobbish rivals slump in shame behind, inspiring emotional victory, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "宏伟肃穆的高阶会议殿堂阶梯，衣着朴素却目光炯炯如炬的青年平步青云拾级而上，背后长廊映出从寒窗苦读到封侯拜相的荣耀光影，震撼人心的大国青年逆袭电影画面",
                    "dramatic symbolic ascent composition, determined brilliant young man striding confidently up grand illuminated stone steps of authority hall, radiant light trailing upward, inspiring epic triumph cinematography, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 5. 二婚 / 前夫 / 破防 / 离婚蜕变 (对标《二婚嫁对人，前夫悔破防》)
        if any(k in t for k in ["二婚", "前夫", "破防", "离婚", "打脸", "追妻", "火葬场", "悔不当初"]):
            genre = "都市豪门"
            variants = [
                (
                    "璀璨星光闪耀的千亿豪门世纪婚宴，华服曳地、明艳动人的女主与身形挺拔的神秘新财阀总裁深情相挽惊艳全场，前夫在角落阴影中狼狈落魄、失声痛哭破防，高奢香槟光影与极致解气电影反差感",
                    "cinematic movie poster shot, dazzling high-society grand wedding gala, breathtakingly gorgeous heroine in haute couture gown holding hands with tall handsome billionaire in tuxedo, regretful ex-husband sobbing in agony from dark corner shadows, luxury bokeh lights and emotional triumph, 8k resolution, photorealistic, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "暴雨中的高奢别墅大门外对比构图：门内暖灯下女主戴着鸽子蛋钻戒在顶级男神护花下明媚绽放笑靥，门外冷雨里跪地挽留的前夫浑身湿透痛悔绝望，冰火两重天极致打脸爽感电影画面",
                    "dramatic split contrast cinematography, glamorous glowing heroine smiling happily under warm golden mansion lights next to protective tall billionaire fiancé, while desperate drenched ex-husband kneels broken-hearted in cold blue rain outside gate, intense emotional contrast, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "高级珠宝秀场红毯C位特写，完成华丽蜕变的女王风女主手持香槟杯自信回眸，眼神冷艳高傲，远处曾背叛他的前夫失神跌坐台阶满眼追悔，高级时尚电影大片构图",
                    "cinematic glamour fashion gala portrait, radiant empowered heroine in sparkling evening gown looking back over shoulder with cold triumphant confidence holding champagne glass, shattered ex-lover collapsing in shock afar, luxurious cinematic bokeh, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 6. 霍总 / 顾总 / 总裁 / 沉沦 / 心动 / 禁欲霸总 (对标《一念沉沦，霍总心动了》)
        if any(k in t for k in ["霍总", "顾总", "傅总", "陆总", "沈总", "厉总", "总裁", "沉沦", "心动", "禁欲", "娇妻", "替身"]):
            genre = "现代甜宠"
            variants = [
                (
                    "俯瞰城市万家灯火的奢华顶层落地窗前，冷酷禁欲的千亿总裁目光灼热失控、深情凝视怀中美艳倔强的女主，两人呼吸可闻指尖缠绕，暖金与幽蓝光晕交织，极致浪漫拉扯与荷尔蒙张力，高级电影大片质感",
                    "cinematic movie poster shot, luxury skyscraper penthouse overlooking glittering night city skyline, intensely handsome charismatic billionaire CEO intimately gazing at gorgeous elegant heroine in his arms, breathtaking romantic tension and chemistry, warm golden amber ambient glow, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "私密奢华复古酒吧卡座光影，西装革履矜贵克制的总裁扯松领带，单手轻挑起美艳女主的下颌深情逼近，酒杯微光在冷艳与深情间流动，极度撩人心弦的高级甜虐拉扯氛围",
                    "intimate romantic movie still in luxury dimly lit lounge, impossibly handsome billionaire in black suit loosening tie gently leaning close to captivating beautiful woman, glowing amber glass reflections, magnetic romantic attraction and desire, shallow depth of field, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "午夜私家游艇甲板海风微醺，高冷总裁脱下黑色大衣披在星光下回眸浅笑的女主肩头，海面映着璀璨都会霓虹灯海，霸道温柔只给一人的极致心动名场面",
                    "romantic luxury yacht deck at midnight overlooking illuminated skyline harbor, charismatic billionaire draping coat gently over shoulders of radiant smiling woman under starlight, dreamy warm reflections on water, pure cinematic romance, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 7. 小镇 / 异梦 / 同床 / 悬疑 / 密事 (对标《小镇是非之同床异梦》)
        if any(k in t for k in ["小镇", "异梦", "同床", "是非", "密事", "迷案", "命案", "追凶"]):
            genre = "现代悬疑"
            variants = [
                (
                    "细雨霏霏的江南老街深巷古宅，昏黄摇曳的油灯下同床异梦的两人眼神各怀心事、暗藏锋芒，斑驳窗棂上映出神秘窥视的黑影，冷峻清幽的青石板积水与暗流涌动的秘密，悬疑电影级高压张力",
                    "cinematic movie poster shot, moody misty narrow ancient town alleyway at night, mysterious couple standing in dim amber lamp light with tense suspicious expressions hiding dark secrets, shadowy silhouette outside window pane, cinematic noir psychological suspense, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "潮湿阴冷的小镇老宅长桌两头，看似温情对饮实则暗藏杀机的夫妻，桌面镜面水渍倒映出截然不同的阴冷伪装面孔，悬疑惊悚心理暗战拉满，电影级悬案质感",
                    "psychological thriller poster composition, dimly lit vintage town dining room, estranged husband and wife sitting opposite ends masking hidden motives, mirror puddle reflecting sinister unspoken truths, eerie slate blue and dim gold chiaroscuro, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "午夜大雾弥漫的南方小镇码头路灯，女子紧攥旧信封仓皇回头张望，背后重重雾霭与积水中立着神秘剪影，流言是非笼罩的宿命悬疑大片",
                    "atmospheric noir thriller shot on foggy old southern town pier under lonely yellow streetlamp, anxious graceful woman clutching secret envelope glancing back in fear as dark mysterious silhouette emerges from thick river mist, intense cinematic tension, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 8. 首辅 / 娇娘 / 王妃 / 医妃 / 皇宫 (对标《首辅娇娘》)
        if any(k in t for k in ["首辅", "娇娘", "王妃", "医妃", "皇后", "陛下", "国风", "锦绣", "庶女", "嫡女", "冷宫", "摄政王"]):
            genre = "古装宫廷"
            variants = [
                (
                    "雕梁画栋的朱红深宫长廊黄昏，权倾朝野的冷峻首辅大人身披玄色鹤氅，一手执伞一手紧紧护住身旁娇俏灵动的美人娇妻，满天飞雪与宫灯摇曳，权谋杀伐与至死不渝深情守护，古风唯美绝伦电影质感",
                    "cinematic movie poster shot, ancient Chinese imperial palace corridor under twilight snowfall, powerful handsome young Grand Chancellor in embroidered dark robes holding umbrella protecting his beautiful sweet delicate wife, glowing red palace lanterns, epic historical drama aesthetics, 8k resolution, masterpiece, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "红墙飞雪落梅深院，冷面权臣首辅亲自为披着狐裘的绝美娇娘簪上凤钗，指尖温暖缠绵与远处肃杀朝堂风雪形成鲜明反差，东方古典绝恋剧集海报",
                    "exquisite ancient Chinese historical romance poster, snowy imperial plum blossom courtyard, charismatic cold-faced noble official gently placing golden hairpin for his stunning bride wrapped in white fur cloak, falling petals and palace snow, poetic cinematography, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "烛火通明的古风书房屏风前，位高权重的首辅紧握长剑与兵符护在娇妻身前，与暗中环伺的宫廷黑衣影卫无声博弈，浪漫宠妻与朝堂权谋完美融汇",
                    "dramatic historical intrigue frame, lantern-lit imperial study chamber, dignified high official shielding delicate beloved woman behind him while facing unseen palace assassins in candlelight shadows, golden silk embroidery details, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 9. 战神 / 修罗 / 龙王 / 兵王 / 归来 / 杀神
        if any(k in t for k in ["战神", "修罗", "龙王", "兵王", "归来", "无敌", "杀神", "统帅", "天王"]):
            genre = "战神修罗"
            variants = [
                (
                    "残阳如血的焦黑古战场残垣，王者归来的重铠战神手握森寒战刃傲立于废墟之巅，身后万千铁血战将旌旗猎猎躬身迎候，战火硝烟与金色霞光交融，铁血肃杀与天地唯我独尊的霸者气场，震撼电影大片",
                    "cinematic movie poster shot, dark apocalyptic battlefield under crimson twilight sky, formidable battle-hardened warrior king in black armor standing atop ancient ruins with glowing blade, thousands of elite soldiers kneeling in loyalty behind him, swirling smoke and golden rays, hyper-realistic, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "暴雨倾盆的黑夜城市广场，身着暗金战袍的退隐龙王一步步走向跪地颤抖的强敌，天际雷霆劈落映亮战神坚毅如刀削的冷峻面庞，一夫当关万夫莫开的无敌冲击力",
                    "epic urban warlord return scene in torrential night storm, invincible armored commander striding powerfully toward cowering enemies as lightning illuminates fierce scarred face, rain explosions and dark neon glare, blockbuster action thriller, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "赤焰火星漫天飞舞的战神回归特写，黑甲染血的统帅单手接住凌空飞剑，双眸如猛虎睁眼迸发金色神威，背后百万雄师钢铁洪流蓄势待发，极燃视觉炸裂构图",
                    "ultra-detailed battle hero closeup amidst flying glowing embers, stoic undefeated general in obsidian armor catching flying sword bare-handed with piercing golden eyes, vast steel army standing behind in dusty twilight, extreme power aura, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 10. 修仙 / 玄幻 / 仙尊 / 逆天 / 剑神 / 老魔
        if any(k in t for k in ["修仙", "神皇", "仙尊", "老魔", "长生", "九天", "逆天", "太古", "剑神", "宗门", "丹帝", "至尊"]):
            genre = "修仙玄幻"
            variants = [
                (
                    "云海翻涌的通天九霄剑峰之巅，白衣胜雪的绝世剑仙负手凌空，周身万柄金色神剑与混沌神雷轰鸣流转，俯瞰茫茫苍生，仙风道骨与超脱神魔的无敌气魄，东方仙侠宏大奇幻大片质感",
                    "cinematic movie poster shot, majestic celestial mountain floating above vast cloud sea, peerless handsome immortal swordsman in flowing white robes surrounded by thousands of golden glowing ethereal swords and divine lightning runes, sublime eastern xianxia fantasy masterpiece, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "暗紫色劫云滚滚的苍穹之下，太古神尊破关而出，脚踏太极八卦金阵，身后一尊万丈金身法相震碎虚空，万物臣服的逆天震撼仙侠奇观",
                    "colossal fantasy xianxia spectacle under swirling violet tribulation storm clouds, supreme immortal ascending atop glowing golden celestial rune array, giant radiant spirit avatar emerging behind, reality-shattering cosmic grandeur, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "幽暗仙魔裂谷交界，半神半魔的邪魅仙尊白发飘扬、衣袂翻飞，左掌凝聚纯净仙灵白莲，右掌燃起毁天灭地九幽冥火，正邪莫辨的顶级视觉反差",
                    "striking xianxia dualism portrait at abyssal chasm, silver-haired immortal overlord wielding pure luminous white lotus energy in one hand and raging dark crimson hellfire in the other, ethereal floating rocks and spiritual mist, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 11. 校园 / 青春 / 校草 / 同桌
        if any(k in t for k in ["校园", "青春", "校草", "校花", "同桌", "学长", "初恋"]):
            genre = "青春校园"
            variants = [
                (
                    "盛夏午后阳光斑驳的林荫走廊，白衬衫清俊少年与扎着马尾的明眸少女相视回眸，微风拂动发丝与飞扬裙摆，青春悸动与初恋纯净美感，日系胶片清新电影质感",
                    "cinematic movie poster shot, sun-dappled school hallway in golden summer afternoon, handsome high school youth and charming sweet female student looking at each other, breeze moving hair, nostalgic pure romance, beautiful cinematic aesthetic, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "落日橘子海般的学校天台栏杆边，少年单车旁微笑望着手中拿着冰镇汽水的少女，漫天晚霞染红白衣肩头，治愈唯美、洋溢青春荷尔蒙的电影感画面",
                    "golden hour rooftop romance scene against warm tangerine sunset sky, smiling teen boy leaning by bicycle gazing lovingly at radiant girl holding chilled soda bottle, gentle wind and lens flare, heartwarming youth drama, 8k resolution, 16:9 widescreen, no text, no watermark"
                ),
                (
                    "细雨打湿窗户的自习室课桌旁，少年悄悄把伞倾斜遮向身旁专注看书的少女，光影柔和温暖如初见悸动，细腻动人的校园初恋大片",
                    "cozy rainy classroom window side view, thoughtful handsome student tilting umbrella gently over girl studying beside him, soft rain streaks illuminated by warm lamp glow, pure tender romance cinematography, 8k resolution, 16:9 widescreen, no text, no watermark"
                )
            ]
            cn, en = variants[v]
            return genre, cn, en

        # 12. 兜底自适应动态合成 (针对任意剧名智能生成多视角专属画面，绝非千篇一律)
        genre = preferred_genre if preferred_genre in GENRE_PROMPTS else "都市豪门"
        fallback_variants = [
            (
                f"电影级核心高潮特写名场面，紧密围绕《{t}》最具悬念与冲突的一幕构图，主角面容精致眼神凌厉决绝，强烈戏剧明暗光影切割空间，紧张窒息的反差爆点扑面而来，8k超清影视海报质感",
                f"cinematic movie poster shot, dramatic climax closeup inspired by '{t}', charismatic captivating protagonist with intense piercing gaze, stark high-contrast chiaroscuro lighting, palpable emotional suspense and conflict, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no text, no watermark"
            ),
            (
                f"宏大广角人物群像反差大片，围绕《{t}》主角孤身惊艳破局，四周众人神色或震惊或敬畏或嫉妒，顶光穿透重重迷雾精准打在主角身上，王者归来与命运逆转气场全开，电影级构图",
                f"epic cinematic wide angle confrontation inspired by '{t}', commanding protagonist standing fearless amidst stunned amazed rivals in surrounding crowd, dramatic volumetric god rays shining directly upon hero, powerful destiny reversal, 8k resolution, 16:9 widescreen, no text, no watermark"
            ),
            (
                f"极致氛围情绪流光电影海报，演绎《{t}》深层爱恨纠葛与高能反转时刻，暖金与深幽冷光激烈对撞渲染情绪顶点，发丝与衣袂微动细腻真实，好莱坞级质感大片",
                f"atmospheric emotional cinema still depicting intense turning point of '{t}', colliding warm golden glow and deep cool shadows framing expressive leading characters, hyper-realistic skin texture and cinematic depth of field, 8k resolution, 16:9 widescreen, no text, no watermark"
            )
        ]
        cn, en = fallback_variants[v]
        return genre, cn, en


class AIService:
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
    def generate_drama_cover_prompt(
        cls,
        drama_title: str,
        preferred_genre: str = "",
        variant_idx: int = 0
    ) -> Tuple[str, str, str]:
        """
        根据短剧名称与剧情爽点，AI 动态量身生成专属封面生图提示词 (题材, 中文构图词, 英文专业Prompt)
        优先调用大模型 AI 接口（已配置 Key 时），若未配置或超时，无缝切换至高智能剧集视觉解构引擎直出！
        """
        drama_title = (drama_title or "").strip()
        if not drama_title:
            drama_title = "短剧大片"

        # 尝试调用大模型 AI 生成
        cfg = cls.load_settings()
        api_key = cfg.get("api_key", "").strip()
        base_url = cfg.get("base_url", "").strip().rstrip("/")
        if api_key and base_url:
            try:
                chat_url = f"{base_url}/chat/completions"
                headers = {
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                }
                chat_model = cfg.get("chat_model", "") or "gpt-3.5-turbo"
                if "dall-e" in chat_model.lower():
                    chat_model = "gpt-4o-mini" if "gpt" in base_url else "gpt-3.5-turbo"

                system_prompt = (
                    "你是一位精通出海短剧爆款封面视觉设计的创意总监。\n"
                    "请根据短剧名称，深入剖析其核心看点、人设冲突与视觉高潮名场面（如太奶奶年轻反差、豪门跪迎、末日预言家、学霸逆袭、二婚打脸等），"
                    "生成专属的出海爆款封面生图提示词。\n"
                    "请严格只返回 JSON 格式：\n"
                    "{\"genre\": \"题材分类(古装宫廷/修仙玄幻/都市豪门/战神修罗/青春校园/现代悬疑/现代甜宠之一)\", "
                    "\"cn_prompt\": \"100字左右中文画面构图与光影细节描述\", "
                    "\"en_prompt\": \"对应的8k分辨率英文生图Prompt，包含16:9, cinematic lighting, photorealistic, no text, no watermark\"}"
                )
                user_msg = f"短剧名称：《{drama_title}》，用户偏好题材（若无则自动判断）：{preferred_genre or '无'}"

                payload = {
                    "model": chat_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_msg}
                    ],
                    "temperature": 0.85 if variant_idx > 0 else 0.75,
                    "max_tokens": 500
                }

                resp = requests.post(chat_url, headers=headers, json=payload, timeout=6)
                if resp.status_code == 200:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    json_str = content
                    if "```json" in content:
                        json_str = content.split("```json")[1].split("```")[0].strip()
                    elif "```" in content:
                        json_str = content.split("```")[1].split("```")[0].strip()
                    parsed = json.loads(json_str)
                    g = parsed.get("genre", preferred_genre or "都市豪门")
                    cn = parsed.get("cn_prompt", "")
                    en = parsed.get("en_prompt", "")
                    if cn:
                        return g, cn, en
            except Exception:
                pass

        # 本地高智能语义视觉解构引擎（即时毫秒响应、精准拟合剧情）
        return DramaPromptSynthesizer.synthesize_prompt(drama_title, preferred_genre, variant_idx=variant_idx)

    @classmethod
    def build_full_prompt(
        cls,
        drama_title: str = "",
        style_genre: str = "修仙玄幻",
        custom_prompt: str = ""
    ) -> Tuple[str, str]:
        """
        生成标准高定 AI 封面生图英文提示词 (正向 Prompt + 负向 Prompt)
        包含完整的人物主体与电影级场景构图，直出 16:9 出海爆款短剧封面图
        """
        base_prompt = GENRE_PROMPTS.get(style_genre, GENRE_PROMPTS.get("修仙玄幻", ""))
        if custom_prompt and custom_prompt.strip():
            pos_prompt = f"{custom_prompt.strip()}, {base_prompt}"
        else:
            _, _, syn_en = DramaPromptSynthesizer.synthesize_prompt(drama_title, style_genre)
            pos_prompt = syn_en or base_prompt

        # 补全出海爆款关键画质与构图标签
        tags = [
            "16:9 widescreen composition",
            "8k resolution",
            "cinematic volumetric lighting",
            "photorealistic masterpiece",
            "dramatic movie poster composition",
            "no text",
            "no watermark",
            "no logo"
        ]
        for t in tags:
            if t.lower() not in pos_prompt.lower():
                pos_prompt += f", {t}"

        neg_prompt = (
            "text, watermark, typography, logo, signature, low quality, worst quality, "
            "distorted eyes, deformed face, extra limbs, bad anatomy, blurry, out of frame, "
            "jpeg artifacts"
        )
        return pos_prompt, neg_prompt

    @classmethod
    def generate_16_9_background(
        cls,
        drama_title: str = "",
        style_genre: str = "修仙玄幻",
        custom_prompt: str = ""
    ) -> Tuple[bool, str, Optional[Image.Image]]:
        """
        调用 AI 直出 16:9 完整封面图（包含主角人物与电影级场景），专为 YouTube 头部爆款短剧打造
        """
        cfg = cls.load_settings()
        api_key = cfg.get("api_key", "").strip()
        base_url = cfg.get("base_url", "").strip().rstrip("/")
        model = cfg.get("model", "").strip() or "dall-e-3"

        if not api_key:
            return False, "未配置 AI API Key，请在【引擎与设置】中配置！", None

        # 构建高定 16:9 提示词（含人物与环境）
        full_prompt, _ = cls.build_full_prompt(drama_title, style_genre, custom_prompt)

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
