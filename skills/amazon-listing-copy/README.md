# 亚马逊 Listing 文案

给已保存的新品 SKU 撰写标题、五条卖点、描述和后台搜索词，并在本地 AMZ 商品上架工作台校验、预览和回填。

## 安装与检查

将以下内容发给自己的 Codex：

> 请从 GitHub 仓库 Jacksocool24/team-codex-skills 安装 skills/amazon-listing-copy。我的 AMZ 商品上架工作台目录是 [本机实际目录]，请用工作台的 Python 环境验证文案服务能正常加载。

也可以把本目录完整复制到 `~/.codex/skills/amazon-listing-copy`。在新的 Codex 会话中使用 `$amazon-listing-copy`。

完整流程依赖团队另行提供的 AMZ 商品上架工作台、对应 Python 环境及本机草稿数据库。请确认工作台根目录内有 `spapi_app/listing_copy_cli.py`。若尚未安装工作台，请先向团队获取。以下 PowerShell 命令可用工作台的 Python 检查服务加载情况，再列出本机草稿。

```powershell
$skillScript = Join-Path $env:USERPROFILE '.codex/skills/amazon-listing-copy/scripts/listing_copy.py'
$amzWorkspace = 'D:\你的工作台目录'
python -X utf8 $skillScript --workspace $amzWorkspace schema
python -X utf8 $skillScript --workspace $amzWorkspace list
```

## 第一次使用

1. 在 AMZ 工作台「商品上架」创建或选择新品草稿，保存实际品牌、尺寸、材质等属性，获取类目属性要求，并记下店铺、站点和 SKU。
2. 准备该品类的大盘 HTML 报告，或明确指定包含 H10 关键词的历史快照、品类、来源和日期。
3. 在 Codex 发送以下请求，将方括号内的示例替换成自己的资料。

> 请用 $amazon-listing-copy 给 [店铺] 的 [美国站] 新品草稿 [SKU] 写英文 Listing。工作台在 [本机路径]，大盘报告在 [HTML 文件路径]。请根据已保存的商品事实生成标题、五条卖点、商品描述和后台搜索词，运行本地校验，暂存方案，告诉我方案编号和需要核对的地方。

4. 在「商品上架 → 对应 SKU → AI 商品文案」预览结果。审核通过后，在「回填保存」勾选确认，点击「应用文案并保存草稿」。

[完整工作流程](SKILL.md) · [写作与证据规则](references/writing.md)
