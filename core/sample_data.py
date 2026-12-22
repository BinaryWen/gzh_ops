# -*- coding: utf-8 -*-
"""演示数据：确定性伪随机，生成接近真实公众号运营节奏的文章、统计、粉丝与渠道数据。"""
from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import db

START = date(2026, 6, 22)
END = date(2026, 12, 20)
GROWTH_END = date(2026, 12, 21)

TITLES = {
    "产品思考": [
        "为什么好用的小工具，最后都变成了大而全",
        "别急着加功能：先问清楚用户在逃避什么",
        "从一次失败的上线复盘，聊聊灰度发布",
        "产品经理的边界感：哪些事不该你拍板",
        "把复杂留给自己，把简单还给用户",
        "增长停滞时，先别急着换赛道",
        "需求评审会上，最该被追问的三个问题",
        "一个被低估的增长杠杆：把新手指引做短",
        "定价不是算术题，而是价值沟通",
        "当 AI 成为默认能力，产品差异在哪",
        "为什么你的用户访谈，总是问不出真话",
        "从用户路径里，找到被忽略的流失点",
    ],
    "AI 观察": [
        "用了三个月 AI 编程后，我的工作方式变了",
        "别把大模型当搜索引擎用",
        "AI 产品的护城河，可能不在模型本身",
        "当生成变得廉价，判断力反而更值钱",
        "为什么很多 AI 功能，上线即巅峰",
        "把 Agent 当成新同事，而不是新按钮",
        "提示词工程的尽头，是清晰的需求描述",
        "多模态模型落地，先解决这三个小问题",
        "本地小模型，正在悄悄进入日常工作流",
        "AI 硬件的真正难题：找到那个非做不可的理由",
        "从自动化到智能体，中间隔着什么",
        "当每个人都能写代码，产品经理该做什么",
    ],
    "运营复盘": [
        "一篇普通推文被推荐后，我们复盘了这四件事",
        "粉丝不是越多越好：一次掉粉潮的复盘",
        "标题党省下的时间，都会在取关时还回来",
        "公众号改版后，我们调整了更新节奏",
        "一次失败的涨粉活动，问题出在哪",
        "为什么你的推文打开率越来越低",
        "把读者当朋友，而不是流量",
        "内容日历：让更新不再靠灵感",
        "从后台数据里，看见读者的真实偏好",
        "重复推送同一主题，值得吗",
        "做内容矩阵前，先想清楚这三个问题",
        "当阅读量下滑时，先检查这五个细节",
    ],
    "效率工具": [
        "我的桌面里，只留下这七个工具",
        "用双链笔记重建个人知识库",
        "自动化不是目的：我的三条偷懒原则",
        "把重复工作交给脚本之后",
        "信息过载时代，我的输入清单",
        "一个让会议少一半时间的习惯",
        "为什么我开始用纸质本做周计划",
        "用看板管理内容排期，比表格顺手在哪",
        "每天十分钟，整理你的数字工作台",
        "搜索技巧：更快找到你要的那份资料",
        "让 AI 帮你读长文档，而不是替你思考",
        "我的每周回顾模板，以及它为什么有效",
    ],
    "读书笔记": [
        "读《小而美》：小团队如何做出好生意",
        "读《思考，快与慢》：我们如何被直觉带走",
        "读《写作是门手艺》：把话说明白并不容易",
        "读《纳瓦尔宝典》：把自己产品化",
        "读《原则》：痛苦加反思等于进步",
        "读《深度工作》：专注是一种稀缺能力",
        "读《创新者的窘境》：好管理为什么会杀死好公司",
        "读《卡片笔记写作法》：让想法自己长大",
        "读《影响力》：六个被反复使用的开关",
        "读《少有人走的路》：成熟从承担责任开始",
        "读《从0到1》：寻找那个反共识的答案",
        "读《置身事内》：理解脚下的经济逻辑",
    ],
    "生活随笔": [
        "冬至这天，给自己煮了一碗面",
        "通勤路上，我关掉了播客",
        "周末去爬山，顺便把手机调成了飞行模式",
        "为什么我开始在晚上十点后不看工作消息",
        "租来的房子，也值得好好布置",
        "养了一盆薄荷之后",
        "记录是一件很治愈的事",
        "和很久没见的朋友吃了顿饭",
        "城市里那些适合发呆的角落",
        "慢下来之后，才看见生活本来的样子",
        "给自己留一个没有安排的下午",
        "今年最后一个月，我想做的三件小事",
    ],
}

DIGESTS = {
    "产品思考": [
        "从真实业务场景出发，拆解一个常被忽略的产品决策。",
        "功能不是越多越好。回到用户的真实任务，很多问题会变得清晰。",
        "把这次踩过的坑写下来，希望对正在做同类产品的你有一点帮助。",
    ],
    "AI 观察": [
        "记录一线使用体验，不吹不黑，只谈真正改变工作方式的部分。",
        "当模型能力快速拉平，产品与判断力会成为新的分水岭。",
        "关于 AI 落地的一点冷思考：先找到问题，再谈工具。",
    ],
    "运营复盘": [
        "把后台数据和一线体感放在一起看，复盘一次真实的内容实验。",
        "阅读量之外，还有哪些信号值得我们认真对待？",
        "这是一篇写给内容同行的复盘笔记，含具体做法与踩坑记录。",
    ],
    "效率工具": [
        "分享一套能坚持下来的方法，以及途中踩过的坑。",
        "工具只是脚手架，真正起作用的是背后的工作流。",
        "少即是多：我的数字工作台整理心得。",
    ],
    "读书笔记": [
        "书里的一个观点，加上一点自己的实践和怀疑。",
        "读完合上书，真正留下来的那几句话。",
        "不是内容摘要，而是一次与作者的对话。",
    ],
    "生活随笔": [
        "一些不那么重要、但值得记下来的日常。",
        "生活不是待办清单，偶尔也需要留白。",
        "写于一个普通的晚上，记录此刻的心情。",
    ],
}

RELATED_TAGS = {
    "产品思考": ["AI 观察", "运营复盘", "效率工具"],
    "AI 观察": ["产品思考", "效率工具"],
    "运营复盘": ["产品思考", "效率工具"],
    "效率工具": ["AI 观察", "产品思考", "读书笔记"],
    "读书笔记": ["产品思考", "生活随笔", "效率工具"],
    "生活随笔": ["读书笔记"],
}

QUALITY = {"产品思考": 1.08, "AI 观察": 1.14, "运营复盘": 0.96, "效率工具": 1.02, "读书笔记": 0.86, "生活随笔": 0.9}
FINISH_BASE = {"产品思考": 0.47, "AI 观察": 0.45, "运营复盘": 0.44, "效率工具": 0.52, "读书笔记": 0.41, "生活随笔": 0.55}
SHARE_BASE = {"产品思考": 0.071, "AI 观察": 0.076, "运营复盘": 0.083, "效率工具": 0.061, "读书笔记": 0.066, "生活随笔": 0.055}

CHANNELS = ["公众号消息", "聊天会话", "朋友圈", "公众号主页", "搜一搜", "推荐", "其他"]
CHANNEL_W = {
    "产品思考": [0.27, 0.09, 0.10, 0.08, 0.13, 0.30, 0.03],
    "AI 观察": [0.21, 0.07, 0.09, 0.06, 0.16, 0.38, 0.03],
    "运营复盘": [0.25, 0.09, 0.08, 0.09, 0.10, 0.36, 0.03],
    "效率工具": [0.23, 0.08, 0.12, 0.08, 0.16, 0.30, 0.03],
    "读书笔记": [0.26, 0.09, 0.14, 0.08, 0.12, 0.28, 0.03],
    "生活随笔": [0.30, 0.10, 0.18, 0.09, 0.08, 0.22, 0.03],
}

DECAY = [0.22, 0.21, 0.13, 0.085, 0.06, 0.045, 0.035, 0.028, 0.022, 0.018, 0.014, 0.011, 0.009, 0.0075, 0.006, 0.005, 0.004, 0.0035, 0.003, 0.0025, 0.002, 0.0018, 0.0016, 0.0014, 0.0012, 0.001, 0.0009, 0.0008, 0.0007, 0.0006]


def _pick_dates(rng: random.Random, n: int) -> list[date]:
    dates: list[date] = []
    cur = START + timedelta(days=rng.randint(0, 1))
    while cur <= END:
        dates.append(cur)
        cur += timedelta(days=rng.choice([2, 2, 2, 3, 3]))
    # 若数量不足，在空档中补日期
    while len(dates) < n:
        cand = START + timedelta(days=rng.randint(0, (END - START).days))
        if cand not in dates:
            dates.append(cand)
    dates = sorted(set(dates))
    if len(dates) > n:
        # 均匀抽样保留 n 个，并确保最后一天在范围内
        idx = [round(i * (len(dates) - 1) / (n - 1)) for i in range(n)]
        dates = [dates[i] for i in sorted(set(idx))]
    return dates


def _weighted_tag(rng: random.Random, growth_pos: float) -> str:
    # 随账号成长，AI 与产品类占比逐渐提高
    weights = {
        "产品思考": 20,
        "AI 观察": 15 + 9 * growth_pos,
        "运营复盘": 17,
        "效率工具": 16,
        "读书笔记": 15,
        "生活随笔": 15 - 4 * growth_pos,
    }
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys], k=1)[0]


def build_demo_data(seed: int = 20261222) -> dict:
    rng = random.Random(seed)
    n = 72
    dates = _pick_dates(rng, n)
    # 从早到晚发完所有标题，保证每个主题 12 篇
    pools = {k: list(v) for k, v in TITLES.items()}
    for k in pools:
        rng.shuffle(pools[k])
    tag_cycle: list[str] = []
    base_tags = list(TITLES.keys())
    while len(tag_cycle) < n:
        block = base_tags[:]
        rng.shuffle(block)
        tag_cycle.extend(block)
    tag_cycle = tag_cycle[:n]
    # 让时间后段多一点 AI / 产品
    tag_cycle.sort(key=lambda t: {"AI 观察": 2.0, "产品思考": 1.4, "效率工具": 0.6, "运营复盘": 0.2, "读书笔记": -0.5, "生活随笔": -1.2}[t] * rng.uniform(0.6, 1.4))
    # 修正数量：每个主题 12 篇
    counts = defaultdict(int)
    fixed: list[str] = []
    for t in tag_cycle:
        if counts[t] < 12:
            fixed.append(t)
            counts[t] += 1
    for t in base_tags:
        while counts[t] < 12:
            fixed.append(t)
            counts[t] += 1
    tag_cycle = fixed[:n]
    rng.shuffle(fixed)
    # 再按日期顺序安排
    tag_cycle = fixed

    articles: list[dict] = []
    for i, d in enumerate(dates):
        tag = tag_cycle[i]
        title = pools[tag].pop()
        tags = [tag]
        if rng.random() < 0.28:
            tags.append(rng.choice(RELATED_TAGS[tag]))
        growth_pos = i / max(1, n - 1)
        growth_factor = 0.62 + 0.72 * (growth_pos ** 0.85) + 0.05 * math.sin(growth_pos * math.pi * 5)
        base = 800 * QUALITY[tag] * growth_factor
        reads = int(base * rng.lognormvariate(0, 0.43))
        roll = rng.random()
        if roll < 0.065:
            reads = int(reads * rng.uniform(3.0, 5.4))
        elif roll < 0.15:
            reads = int(reads * rng.uniform(0.35, 0.55))
        reads = max(120, reads)
        finish = FINISH_BASE[tag] + rng.gauss(0, 0.065)
        if roll < 0.065:
            finish -= 0.03
        finish = round(min(0.78, max(0.2, finish)), 4)
        share_rate = max(0.025, SHARE_BASE[tag] + rng.gauss(0, 0.014))
        shares = max(0, int(round(reads * share_rate)))
        likes = max(0, int(round(reads * rng.uniform(0.026, 0.046))))
        wow = max(0, int(round(reads * rng.uniform(0.012, 0.025))))
        comments = max(0, int(round(reads * rng.uniform(0.005, 0.012) + rng.uniform(0, 2))))
        hour = rng.choices([7, 8, 12, 20, 21, 22], weights=[18, 22, 10, 22, 18, 10], k=1)[0]
        minute = rng.randint(0, 59)
        dt = datetime(d.year, d.month, d.day, hour, minute)
        digest = rng.choice(DIGESTS[tag]).replace("这次踩过的坑", "这次踩过的坑")
        appmsgid = 2247484000 + i + 17
        idx = 1
        articles.append(
            {
                "msgid": f"{appmsgid}_{idx}",
                "appmsgid": str(appmsgid),
                "idx": idx,
                "title": title,
                "digest": digest,
                "link": f"https://mp.weixin.qq.com/s/demo_{appmsgid}",
                "cover": "",
                "author": "山窗",
                "is_original": 0 if rng.random() < 0.08 else 1,
                "publish_ts": int(dt.timestamp()),
                "publish_date": d.isoformat(),
                "publish_datetime": dt.strftime("%Y-%m-%d %H:%M"),
                "sent_status": int(reads * 1.65),
                "del_type": 0,
                "read_num": int(round(reads * rng.uniform(1.12, 1.32))),
                "like_num": wow,
                "old_like_num": likes,
                "comment_num": comments,
                "share_num": shares,
                "reward_money": round(reads * rng.uniform(0, 0.004), 2) if rng.random() < 0.24 else 0,
                "copyright_type": 1 if rng.random() > 0.08 else 2,
                "ptype": 0 if rng.random() < 0.78 else 1,
                "tags": tags,
                "note": "",
                "read_user": reads,
                "share_user": shares,
                "finish": finish,
                "delivered_ratio": rng.uniform(0.9, 1.0),
                "primary_tag": tag,
            }
        )
    articles.sort(key=lambda a: a["publish_ts"])

    # 粉丝逐日增长
    pub_date_map: dict[str, list[dict]] = defaultdict(list)
    for a in articles:
        pub_date_map[a["publish_date"]].append(a)
    growth_rows = []
    cum = 11800
    day = START - timedelta(days=1)
    prev_reads_est = 0.0
    while day < GROWTH_END:
        nxt = day + timedelta(days=1)
        pub = pub_date_map.get(nxt.isoformat(), [])
        today_reads_pool = sum(a["read_user"] for a in pub)
        drift = 0.02 * today_reads_pool * 0.35 + 0.00006 * today_reads_pool * 0.2 + 0.0
        net = 26 + 0.022 * today_reads_pool + 0.035 * prev_reads_est + rng.gauss(0, 9) + 0.025 * (nxt - START).days
        if pub:
            net += 8 + 0.006 * today_reads_pool
        if rng.random() < 0.06:
            net -= rng.uniform(15, 45)
        net = int(round(net))
        cancel = max(2, int(rng.gauss(11, 4)))
        new = max(0, net + cancel)
        cum += net
        growth_rows.append(
            {
                "date": nxt.isoformat(),
                "new_user": new,
                "netgain_user": net,
                "cancel_user": cancel,
                "cumulate_user": cum,
            }
        )
        prev_reads_est = today_reads_pool * 0.24
        day = nxt

    followers_at = {r["date"]: r["cumulate_user"] for r in growth_rows}
    # 把发布日粉丝数回填到文章中，计算送达阅读率
    for a in articles:
        d = date.fromisoformat(a["publish_date"])
        fb = followers_at.get(d.isoformat()) or followers_at.get((d - timedelta(days=1)).isoformat()) or 11800
        delivered = max(200, int(fb * a["delivered_ratio"]))
        a["read_rate"] = round(min(0.95, max(0.01, a["read_user"] / delivered)), 4)
        a["delivered"] = delivered

    # 每日 × 渠道阅读人数
    daily_channel: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for a in articles:
        d0 = date.fromisoformat(a["publish_date"])
        tag = a["primary_tag"]
        weights = [w * rng.uniform(0.86, 1.14) for w in CHANNEL_W[tag]]
        wsum = sum(weights)
        cweights = [w / wsum for w in weights]
        available = min(len(DECAY), (GROWTH_END - d0).days + 1)
        decay = DECAY[:available]
        dsum = sum(decay) or 1
        for k, dv in enumerate(decay):
            day_key = (d0 + timedelta(days=k)).isoformat()
            reads_day = a["read_user"] * dv / dsum
            for ch, cw in zip(CHANNELS, cweights):
                daily_channel[day_key][ch] += reads_day * cw

    all_dates = []
    day = START
    while day <= GROWTH_END:
        all_dates.append(day.isoformat())
        day += timedelta(days=1)

    daily_reads_rows = []
    daily_totals: dict[str, int] = {}
    for ds in all_dates:
        total = 0
        for ch in CHANNELS:
            val = int(round(daily_channel[ds].get(ch, 0)))
            daily_reads_rows.append({"date": ds, "channel": ch, "reads": val})
            total += val
        daily_reads_rows.append({"date": ds, "channel": "全部", "reads": total})
        daily_totals[ds] = total

    # 每日互动
    total_reads = sum(a["read_user"] for a in articles) or 1
    total_shares = sum(a["share_user"] for a in articles)
    pub_count = defaultdict(int)
    for a in articles:
        pub_count[a["publish_date"]] += 1
    daily_activity_rows = []
    for ds in all_dates:
        tot = daily_totals[ds]
        daily_activity_rows.append(
            {
                "date": ds,
                "share_user": int(round(total_shares * tot / total_reads * rng.uniform(0.92, 1.08))),
                "read_original": int(round(tot * rng.uniform(0.009, 0.016))),
                "favorite": int(round(tot * rng.uniform(0.028, 0.042))),
                "publish_count": pub_count.get(ds, 0),
            }
        )

    # 单篇 × 渠道
    article_channel_rows = []
    for a in articles:
        tag = a["primary_tag"]
        weights = [w * rng.uniform(0.9, 1.1) for w in CHANNEL_W[tag]]
        wsum = sum(weights)
        cvals = [int(round(a["read_user"] * w / wsum)) for w in weights]
        csum = sum(cvals) or 1
        for ch, v in zip(CHANNELS, cvals):
            article_channel_rows.append(
                {
                    "channel": ch,
                    "pubdate": a["publish_date"],
                    "title": a["title"],
                    "reads": v,
                    "pct": round(v / csum, 4),
                }
            )

    return {
        "articles": articles,
        "growth": growth_rows,
        "daily_reads": daily_reads_rows,
        "daily_activity": daily_activity_rows,
        "article_channels": article_channel_rows,
    }


DEMO_DRAFTS = [
    {
        "title": "选题：当 AI 成为默认能力，产品差异在哪",
        "digest": "当模型能力不再是壁垒，产品经理还能靠什么做出差异？",
        "author": "山窗",
        "tags": ["AI 观察", "产品思考"],
        "theme": "ink",
        "status": "idea",
        "planned_date": "2026-12-28",
        "body_md": """## 核心问题

当所有产品都能调用同一条模型 API，用户为什么还要选择你？

## 可以展开的三个方向

- **场景深度**：不是「支持 AI」，而是把某一个高频任务做到不用教。
- **数据飞轮**：用户每一次修改，是否让下一次生成更准确？
- **信任设计**：哪些事必须让用户确认，哪些事可以自动完成？

> 先别急着写功能清单。差异往往藏在「我们选择不做什么」里。

## 待补充

- 找两个真实案例做对照
- 补一张用户任务路径图
""",
    },
    {
        "title": "用了三个月 AI 编程后，我的工作方式变了",
        "digest": "不是「AI 帮我写代码」这么简单，而是从写实现，变成了写清楚问题。",
        "author": "山窗",
        "tags": ["AI 观察", "效率工具"],
        "theme": "tech",
        "status": "draft",
        "planned_date": "2026-12-24",
        "body_md": """## 从「怎么写」到「写什么」

三个月前，我把 AI 编程当成一个更快的自动补全。现在回头看，真正改变的不是敲键盘的速度，而是我开始更早地思考：**这个问题真的需要写代码吗？**

## 三个具体变化

1. **先写验收标准，再让 AI 动手。** 说不清楚「怎样算对」，生成得越快，返工越多。
2. **把大任务拆成可以被检查的小块。** 一次只让 AI 改一个模块，比一次性重写整个项目可靠。
3. **保留自己的判断。** 能跑通不等于能上线，边界条件、异常处理和数据一致性，仍然要人来兜底。

> AI 放大了清晰思考的收益，也放大了模糊需求的代价。

## 一个提醒

工具会越来越强，但「把问题定义清楚」这件事，短期内仍然是我们自己的功课。

![工作台示意](https://images.unsplash.com/photo-1498050108023-c5249f4df085?auto=format&fit=crop&w=1200&q=80)

## 下周想试试

- 用一份固定检查清单做 Code Review
- 记录每次返工的原因，看看问题出在需求还是实现
""",
    },
    {
        "title": "冬至这天，给自己煮了一碗面",
        "digest": "一年里黑夜最长的一天，适合早点回家，认真吃一顿饭。",
        "author": "山窗",
        "tags": ["生活随笔"],
        "theme": "warm",
        "status": "ready",
        "planned_date": "2026-12-23",
        "body_md": """## 一碗面

冬至下班回家，楼下的小店已经排起了队。我拐进菜市场，买了两个番茄、一把青菜和半斤手擀面。

厨房很小，水开的时候，玻璃窗上起了一层雾。把番茄炒出沙，加水，等它咕嘟咕嘟地冒泡，再把面放进去。整个过程没有什么技巧，却让人很安心。

## 慢一点

这一年过得很快。很多个晚上，我都在赶一篇稿子、改一份方案，或者刷着永远刷不完的信息。很少有机会像今天这样，只专心做一件事。

> 生活不是待办清单，偶尔也需要留白。

面盛出来的时候，外面天已经全黑了。屋里的灯很亮，热气扑在脸上。

## 写在最后

如果你今天也很忙，记得吃顿热饭。冬天很长，但日子会一天天亮起来。
""",
    },
]


def load_demo_data(seed: int = 20261222) -> dict:
    data = build_demo_data(seed)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db.get_db() as conn:
        # 演示数据覆盖文章与统计，但保留草稿（当草稿为空时写入示例草稿）
        existing_drafts = conn.execute("SELECT COUNT(*) AS n FROM drafts").fetchone()["n"]
        conn.execute("DELETE FROM articles")
        conn.execute("DELETE FROM article_stats")
        conn.execute("DELETE FROM user_growth")
        conn.execute("DELETE FROM daily_reads")
        conn.execute("DELETE FROM daily_activity")
        conn.execute("DELETE FROM article_channel_reads")
        conn.execute("DELETE FROM sync_runs")

        for a in data["articles"]:
            conn.execute(
                """
                INSERT INTO articles(msgid, appmsgid, idx, title, digest, link, cover, author, is_original,
                    publish_ts, publish_date, publish_datetime, sent_status, del_type, read_num, like_num,
                    old_like_num, comment_num, share_num, reward_money, copyright_type, ptype, tags, note, created_at, updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    a["msgid"], a["appmsgid"], a["idx"], a["title"], a["digest"], a["link"], a["cover"], a["author"],
                    a["is_original"], a["publish_ts"], a["publish_date"], a["publish_datetime"], a["sent_status"],
                    a["del_type"], a["read_num"], a["like_num"], a["old_like_num"], a["comment_num"], a["share_num"],
                    a["reward_money"], a["copyright_type"], a["ptype"], json.dumps(a["tags"], ensure_ascii=False), "", now, now,
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO article_stats(msgid, ref_date, ptype, title, read_user, share_user,
                    read_subscribe_user, finish_read_rate, read_rate, audio_listen_uv, raw)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    a["msgid"], a["publish_date"], a["ptype"], a["title"], a["read_user"], a["share_user"],
                    int(a["read_user"] * 0.56), a["finish"], a["read_rate"], int(a["read_user"] * 0.022),
                    json.dumps({"read_user": a["read_user"], "share_user": a["share_user"]}, ensure_ascii=False),
                ),
            )

        for g in data["growth"]:
            conn.execute(
                "INSERT INTO user_growth(date, new_user, netgain_user, cancel_user, cumulate_user, raw) VALUES(?,?,?,?,?,?)",
                (g["date"], g["new_user"], g["netgain_user"], g["cancel_user"], g["cumulate_user"], "{}"),
            )
        conn.executemany("INSERT INTO daily_reads(date, channel, reads) VALUES(:date, :channel, :reads)", data["daily_reads"])
        conn.executemany(
            "INSERT INTO daily_activity(date, share_user, read_original, favorite, publish_count) VALUES(:date, :share_user, :read_original, :favorite, :publish_count)",
            data["daily_activity"],
        )
        conn.executemany(
            "INSERT INTO article_channel_reads(channel, pubdate, title, reads, pct) VALUES(:channel, :pubdate, :title, :reads, :pct)",
            data["article_channels"],
        )

        if existing_drafts == 0:
            for i, d in enumerate(DEMO_DRAFTS):
                conn.execute(
                    "INSERT INTO drafts(title, digest, author, tags, body_md, theme, status, planned_date, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        d["title"], d["digest"], d["author"], json.dumps(d["tags"], ensure_ascii=False), d["body_md"],
                        d["theme"], d["status"], d["planned_date"], now, now,
                    ),
                )

        conn.executemany(
            "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
            [
                ("account_name", "山窗札记"),
                ("account_tagline", "一个产品人的阅读、观察与自言自语"),
                ("report_title", "山窗札记 · 运营数据看板"),
                ("data_source", "demo"),
                ("last_sync_at", now),
                ("last_sync_mode", "demo"),
            ],
        )
        counts = {
            "articles": len(data["articles"]),
            "article_stats": len(data["articles"]),
            "user_growth": len(data["growth"]),
            "daily_reads": len(data["daily_reads"]),
            "daily_activity": len(data["daily_activity"]),
            "article_channel_reads": len(data["article_channels"]),
        }
        conn.execute(
            "INSERT INTO sync_runs(started_at, finished_at, status, mode, scope, message, counts) VALUES(?,?,?,?,?,?,?)",
            (now, now, "success", "demo", "demo", "已载入演示数据：72 篇内容、183 天粉丝与渠道趋势。", json.dumps(counts, ensure_ascii=False)),
        )
    return counts
