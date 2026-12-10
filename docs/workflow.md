# 案例格式与执行流程

## 一、输入：case.json

每个案例是一个独立目录，最小配置：

```json
{
  "schema_version": 1,
  "case_id": "example",
  "title": "回复可理解性评估",
  "query_file": "query.md",
  "versions": {
    "a": {"file": "a.md", "label": "回复A"},
    "b": {"file": "b.md", "label": "回复B"}
  }
}
```

- 至少一份非空回复；版本 id 只允许字母、数字、下划线、连字符。
- 不同版本实际提问不同时，在各版本下分别填 `query_file`。

可选配置（合并进 case.json，不是替换）：

```json
{
  "inventory_file": "inventory.json",
  "general_screening": {"method": "说明候选筛选方法"},
  "sources": [{"id": "project", "level": "E3", "file": "project.md"}],
  "calibrations_file": "calibrations.json"
}
```

- `inventory.json`：候选词表 `[[概念, 正则], ...]`，是调用方提供的候选，不是通用词频库结果。
- `sources`：E1 由实际提问自动提供，E2 为成员对话，E3 为已取得的项目正文；**禁止 E5（Agent 自答）作熟悉度来源**。
- `calibrations.json`：`{"entries": [{"concept", "sense", "familiar", "source"}]}`，只应用于概念和义项均匹配的记录。

## 二、准备

```powershell
plaineval prepare cases\my-case
```

生成两个文件：

- **prepared.json**：原文哈希、源序定位单元、jieba 词性、九层候选、词项及来源字面匹配。
- **review.json**：待填写的裁决模板，全部 `unassessed`，不会自动得 100 分。

`--force` 覆盖已有文件；输入或校准变化后旧裁决不得沿用。

## 三、确认句段并同步逐实例

评审先确认完整句和语段边界，再生成逐实例未核验队列：

```powershell
plaineval instances cases\my-case
```

## 四、填写裁决

依据 `plaineval rubric` 和实际请求，填写 review.json 每个版本的：

- **layered_review**：确认 passages（语段）→ sentences（完整句），59 项指标逐项填 verdict、reason、evidence。
- **instance_review**：每个词、词组、句子、语段、层间关系实例，逐项填适用指标的 verdict。
- **observations**：独立发现，记录 reason、rewrite、dedup_key、原文 locations、diagnosis。
- **terms**：词项熟悉度，核对义项、来源命中、解释是否充分。
- **candidates**：九层规则候选，填 verdict、context_check。

三种结论：

- `clear`：相应检查范围未识别问题，需理由和证据。
- `issue`：识别了问题，需理由和 observation_refs。
- `unassessed`：未完成，不等于通过或失败。

同一缺口跨层、跨指标只归入一个独立问题，不重复计分。

## 五、检查与报告

```powershell
plaineval check cases\my-case
plaineval report cases\my-case --html out\my-case.html
```

- `check` 校验输入哈希、证据跨度、指标覆盖、引用与计分；未完成默认返回非零。`--allow-incomplete` 只放宽完成状态，不放宽证据约束。
- `report` 生成单文件 HTML：原文高亮、有问题的自然语言单元清单、逐问题分析、改写示例。不调用 LLM、Stanza 或重跑候选器。

## 六、多案例汇总

```powershell
plaineval summary cases\case-one cases\case-two --out out\summary
```

均分按各版本全部有效完整样本分别计算；缺失、部分、排除样本不补零。

## 七、命令一览

| 命令 | 作用 |
|---|---|
| `plaineval prepare <dir>` | 生成候选和未判定模板 |
| `plaineval instances <dir>` | 确认句段后同步逐实例队列 |
| `plaineval check <dir>` | 校验裁决并计分 |
| `plaineval report <dir> --html <out>` | 生成单文件 HTML |
| `plaineval summary <dirs...> --out <dir>` | 多案例汇总 |
| `plaineval demo --out <dir>` | 创建合成示例（72/100） |
| `plaineval rubric` | 输出五层 59 项指标及逐实例协议 |
