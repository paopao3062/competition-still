# 字段与证据规范

## 目录

1. 原则
2. 必备字段
3. 事实状态
4. JSON 契约
5. 原文块
6. 信息卡区块
7. 完整性审计

## 1. 原则

- 以文章为主来源，官网只补关键缺项。
- 保留原始措辞，再添加标准化解释。
- 一条事实可以引用多个来源；每个来源必须存在于 `references`。
- 不知道不等于没有。使用 `未明确`，不要填入推测答案。
- 冲突不等于错误。并列展示冲突表述和来源。
- “所有信息”指所有赛事相关信息；公众号关注提示、评论数等仍保留在原文归档，但不强制进入信息卡。

## 2. 必备字段

根据来源实际情况收集以下字段；缺失时显式标记：

### 身份与定位

- 中文正式名称、英文名称、简称、届次、年份
- 主题、口号、赛事类别、目标与关注方向
- 官网、报名入口、文章标题、发布时间

### 组织与人群

- 主办、承办、协办、指导、支持和全球合作伙伴
- 参赛对象、个人/团队资格、团队人数、地域/年龄/身份限制
- 报名费或其他费用

### 地点与时间

- 线上/线下/混合形式
- 城市、场馆、详细地址、时区
- 报名开启与截止
- 作品提交、初赛、复赛、决赛、颁奖、宣讲和辅导节点
- 各赛道不同的截止时间

### 赛道与作品

- 赛道中英文名称、定位、赛题、推荐方向
- 必交/选交材料、格式、篇幅、语言、仓库、Demo 和演示要求
- 模型、API、开源协议、数据授权、隐私、安全和第三方依赖要求

### 评审与奖励

- 评审阶段、形式、维度、权重、晋级数量和答辩形式
- 总奖金池、奖项名、名额、金额、币种、限定词、实物奖励
- 算力、Token、导师、曝光、场景、资本、创业和落地支持
- 奖金发放、身份核验、税务或协议要求

### 参与方式

- 报名步骤、账号要求、官网、表单、二维码和社群
- 联系邮箱、电话、微信、联系人
- 城市活动、答疑渠道、手册和附件

## 3. 事实状态

只使用以下状态：

| 状态 | 含义 | 使用规则 |
| --- | --- | --- |
| 正文明确 | 用户提供的主来源直接写明 | `sources` 至少引用主来源 |
| 官网补充 | 官方页面补齐正文缺项 | 显示 URL 与核验时间 |
| 上下文推断 | 年份、时区等可由上下文合理推出 | 在 `note` 解释推断依据 |
| 未明确 | 来源未公布或无法访问 | 不填写虚构值 |
| 来源冲突 | 两个可靠来源不一致或时间重叠 | 并列保留原始值 |

## 4. JSON 契约

顶层结构：

```json
{
  "metadata": {
    "competition_name": "赛事正式名称",
    "filename_stem": "2026-赛事名称",
    "article_title": "文章标题",
    "captured_at": "2026-07-20T12:00:00+08:00",
    "source_type": "pasted_text",
    "source_url": "https://example.com/article",
    "archive_note": "根据用户提供文字重排；不是原网页像素级复刻"
  },
  "references": [],
  "source_blocks": [],
  "brief": {
    "summary": "一段快速结论",
    "quick_facts": [],
    "sections": []
  },
  "audit": {
    "missing_images": [],
    "unresolved_fields": [],
    "conflicts": [],
    "coverage": {
      "mapped_source_blocks": [],
      "unresolved_source_blocks": []
    }
  }
}
```

`references` 项：

```json
{
  "id": "official-home",
  "label": "赛事官网",
  "type": "official_website",
  "url": "https://example.com/",
  "checked_at": "2026-07-20"
}
```

主来源即使没有可访问 URL，也要建立 reference；`url` 可以为空字符串。

事实项：

```json
{
  "label": "统一报名截止时间",
  "value": "未明确",
  "status": "未明确",
  "sources": ["article", "official-home"],
  "note": "不要用初赛作品截止时间替代报名截止时间"
}
```

允许的状态只有：`正文明确`、`官网补充`、`上下文推断`、`未明确`、`来源冲突`。

## 5. 原文块

所有块必须包含 `id`、`type` 和 `competition_relevant`。

段落或标题：

```json
{
  "id": "B003",
  "type": "paragraph",
  "text": "正文",
  "competition_relevant": true
}
```

缺失图片：

```json
{
  "id": "B004",
  "type": "image_missing",
  "image_number": 1,
  "caption": "原文仅显示“图片”占位",
  "competition_relevant": true
}
```

实际图片：

```json
{
  "id": "B004",
  "type": "image",
  "path": "/absolute/path/image.png",
  "caption": "赛程海报",
  "ocr_text": "图片内文字",
  "competition_relevant": true
}
```

列表：

```json
{
  "id": "B005",
  "type": "list",
  "items": ["第一项", "第二项"],
  "competition_relevant": true
}
```

表格使用 `columns` 和 `rows`；每行单元格数量必须与列数相同。

## 6. 信息卡区块

`brief.quick_facts` 使用事实项数组。

`brief.sections` 支持三种 `kind`：

### facts

```json
{
  "title": "基本信息",
  "kind": "facts",
  "items": [事实项]
}
```

### bullets

```json
{
  "title": "成长支持",
  "kind": "bullets",
  "items": [
    {
      "value": "算力与云资源",
      "status": "正文明确",
      "sources": ["article"],
      "note": ""
    }
  ]
}
```

### table

```json
{
  "title": "赛程",
  "kind": "table",
  "columns": ["时间", "阶段", "内容", "来源/状态"],
  "col_widths": [0.16, 0.18, 0.46, 0.20],
  "rows": [
    ["2026-07-16", "报名开启", "官网上线并开放报名", "正文明确｜article"]
  ]
}
```

`col_widths` 可省略；若提供，其数量必须等于列数且总和大于零。表格中直接写明来源和状态。

## 7. 完整性审计

- `missing_images`：缺失图片块 ID 数组。
- `unresolved_fields`：事实项数组。
- `conflicts`：事实项数组，状态必须为 `来源冲突`。
- `mapped_source_blocks`：已进入信息卡的赛事相关块 ID。
- `unresolved_source_blocks`：无法提取但已解释的赛事相关块 ID。

验证器要求每个 `competition_relevant: true` 的块恰好至少出现在映射或未解决列表之一。非赛事尾部信息可以不映射，但仍会出现在原文归档 PDF。
