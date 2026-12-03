# 亚马逊处理报告判定规则

## 处理报告格式

亚马逊可能返回制表符/CSV文本，也可能返回带有 `Template` 和 `Feed Processing Summary` 工作表的 `.xlsm` 处理汇总文件。读取 `.xlsm` 时：

- `Feed Processing Summary` 的 SKU 统计是整批结果概览；
- `Template` 页第 7 行起的 `Submission Status`、`Number of attributes with errors` 和 SKU 是逐行判定依据；
- 仅读取和分析报告，不改写原文件，也不把处理报告重新当成下一次上传模板。

## 状态判定

| Amazon 状态 | Skill 分类 | 处理方式 |
| --- | --- | --- |
| `SUCCESS` 且属性错误数为 0 | 成功 | 记录 SKU，继续检查后续商品状态 |
| `SUCCESS (OTHER ERROR)` | 已接收待处理/带附加信息 | 不直接当作上传失败；读取错误代码和消息，按代码决定是否等待或修正 |
| `UNSUCCESSFUL`、`ERROR` 或明确失败 | 失败 | 只修正对应 SKU 和字段，重新生成局部更新文件 |
| `WARNING` | 警告 | 保留结果并列入人工复核清单 |

## 已验证的 100521 规则

错误代码 `100521` 的原文是：

> We are reviewing this listing to determine if any additional information is required. Please allow up to 48 hours for this process to complete. You will be notified here if your action is needed, otherwise the listing will be published.

它代表亚马逊已经接收该商品，但正在进行目录/商品信息审核。它不是“某个 Excel 字段填写错误”，也没有指出需要修改的字段。Skill 必须将它归类为 `review`：

1. 不删除该行，不修改 SKU、图片、标题或属性，不在审核期间重复上传同一 SKU；
2. 记录审核开始时间和 SKU，等待最多 48 小时；
3. 之后重新下载处理结果，或在当前店铺的商品/库存状态中核对是否已生成 ASIN、是否可售；
4. 如果 48 小时后仍未发布，再根据新的具体错误代码处理。只有出现明确的字段错误或 `UNSUCCESSFUL`，才重做该 SKU；
5. 这批报告如果显示“41 个已处理、15 个成功、26 个成功但有其他错误、0 个失败”，应报告为“41 个已接收，26 个待审核”，不能报告为“26 个上传失败”。

## 生成器的前置修正

下一次生成父子变体表格时，必须继续使用当前店铺新下载的模板，并在上传前检查：

- `Submission Status`、错误数和 SKU 列不属于待上传数据，不得把上一份处理结果页当成空白模板；
- 每个父体/子体行都使用唯一 SKU，父体关系和变体组合完整；
- 处理报告中的 `SUCCESS (OTHER ERROR)` 不能触发整批重建，必须按代码拆分为等待项、警告项和真实失败项；
- 图片、品牌、类目、价格和库存等事实字段仍按模板驱动和产品资料档案校验，不能为了绕过审核随意替换值。
