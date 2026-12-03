# 文案结果到 XLSM 的适配合同

批量上架 Skill 可以调用 `$amazon-listing-copy`，但两者保持独立职责：

- Listing 文案 Skill 根据大盘报告、H10 关键词和已确认商品事实，逐 SKU 生成标题、五点、商品描述和后台搜索词。
- 批量上架 Skill 读取当前店铺刚下载的 XLSM，按模板字段和 SKU 行写入结果，并继续负责商品属性、FBM、图片、枚举值和最终表格完整性检查。
- 父子变体必须按每个 SKU 生成和检查文案。不能只生成父体文案后机械复制给所有子体。

## 输入

支持 Listing 文案 Skill 的单 SKU结果：

```json
{
  "sku": "Blanket-5060-0001",
  "content": {
    "title": "...",
    "bullets": ["...", "...", "...", "...", "..."],
    "description": "...",
    "search_terms": "..."
  },
  "evidence": [],
  "keyword_plan": [],
  "missing_facts": [],
  "advisories": [],
  "notes_zh": "..."
}
```

也支持：

```json
{
  "items": [
    {"sku": "Blanket-5060-0001", "content": {}},
    {"sku": "Blanket-5060-0002", "content": {}}
  ]
}
```

每个输入 SKU 必须在当前 XLSM 的数据行中存在；模板中已有的每个非空 SKU 也必须有一份文案结果。这样可以避免只更新部分变体，却误把文件当成完整批量文件上传。

## 字段映射

映射依据是当前模板第 5 行的 API 字段名，不使用固定列字母：

| 文案结果 | XLSM 字段 |
| --- | --- |
| `content.title` | `item_name[...]#1.value` |
| `content.bullets[0..4]` | `bullet_point[...]#1..#5.value` |
| `content.description` | `product_description[...]#1.value` |
| `content.search_terms` | `generic_keyword[...]#1.value` |

脚本会唯一定位这些字段。缺列、重复列或 bullet 少于 5 列会阻断输出。

## 阻断规则

- `missing_facts` 非空时阻断；不能用关键词报告或竞品资料补造商品事实。
- 标题必须非空且不超过 200 个字符。
- 五点必须恰好 5 条，每条非空且不超过 500 个字符。
- 商品描述必须非空且不超过 2000 个字符。
- 后台搜索词按 UTF-8 计数，不得超过 249 字节。
- SKU 重复、文案 SKU 与模板 SKU 不一致、模板没有数据行、模板没有所需字段时阻断。
- `advisories`、`evidence`、`keyword_plan` 和 `notes_zh` 保留到文案审计 JSON，不写入亚马逊不支持这些内容的列。

只有全部 SKU 通过文案检查后才输出新的 XLSM。原始模板不被修改；脚本通过 ZIP/XML 只替换 `Template` 工作表，保留宏、隐藏工作表、数据验证和其他模板部件。

## 命令

```powershell
python -X utf8 `
  "$env:USERPROFILE\.codex\skills\amazon-bulk-listing\scripts\map_listing_copy_to_template.py" `
  "D:\path\当前店铺空白或已生成模板.xlsm" `
  "D:\path\每个SKU的listing-copy-results.json" `
  "D:\path\最终批量上架表格_含文案.xlsm"
```

先用 `--dry-run` 只生成审计报告；正式输出后，把 `-copy-audit.json` 和字段完成报告一起保存。审计信息用于追溯关键词和事实依据，不要上传给亚马逊。
