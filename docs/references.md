# 文献与方法边界

## 理论与实现参考

以下文献支持分析概念，不直接证明某条表达有错。五层指标、59 项判据和实例计分均为操作性设计，不是这些论文规定的权重或已独立验证的标准量表。

- [Xue (2008), Labeling Chinese Predicates with Semantic Roles](https://aclanthology.org/J08-2004/)：谓词及参与角色分析。
- [UD 中文 acl](https://universaldependencies.org/zh/dep/acl.html) 及 [conj](https://universaldependencies.org/zh/dep/conj.html)：修饰及并列关系。
- [Wu et al. (2023), QUDeval](https://aclanthology.org/2023.emnlp-main.325/)：当前待回答问题与篇章推进约束。
- [RST 关系定义](https://www.sfu.ca/rst/01intro/definitions.html)：背景、证据、因果与让步。
- [Barzilay & Lapata (2008)](https://doi.org/10.1162/coli.2008.34.1.1)：实体连续性思想。
- [jieba](https://github.com/fxsjy/jieba)：分词与词性，只提供候选。
- [Stanza 依存接口](https://stanfordnlp.github.io/stanza/depparse.html)：可选依存旁证。

## 明确没做的

- **没有自动 judge API**：语义判断由人工或会话中的 LLM 依据 rubric 完成，代码不自行裁决。
- **没有完整成分树、SRL 或共指解析器**：括号结构、论元关系、指代链由评审写出，工具只给候选。
- **没有自动信息增量解析器**：不按连接词配额、实体重叠率、指代距离或否定词数量判错。
- **指标不是权重**：59 项是判据索引，不是扣分项目；分数只由「有问题的自然语言单元数」决定。
- **不验证外部事实**：内部一致性只依据已有文本，不冒充现实业务核验。

## 复现性边界

程序检查证明的是定位、覆盖、数据一致性与计分行为，不证明语义判断正确或新项目上的准确率。重新让 LLM 评审可能有差异，应记录评审身份、提示词版本、参数并独立校准。未完成、部分和排除的样本不补零，不当作受控版本胜负实验。
