# R 判题逐题核验

本轮核对 18 个专题、92 题。76 道运行题逐题计算，对照实际判题器。R 4.6.2 原运行路径得到 45 个结果。其余 31 个结果用本机可用的等价实现复算，未核验所需第三方包的调用。16 道开放题逐题校对评分标准，未请求模型评分。

判题允许指定的 R 输出表示。十进制以精确值比较，可用尾零或科学计数法，仍须按题面要求完成舍入。字符串大小写、值顺序以及指定行列关系参与比较。原运行题数据是固定样例，判题验证标准输出。绘图产物、文件参数以及是否使用指定计算方法没有自动验证。

GLM 五题共用修订后的训练样例。旧数据的二分类结果由工龄区间完全分开，系数受数值迭代影响。修订数据仍保留负向趋势，且有交叉类别。混合模型题加入组内残差以避免完全直线带来的退化，固定效应斜率仍为 5。

R 真机使用 Rscript，由课程运行器启动。等价复算使用 base R 或自带 nlme，同样通过 Rscript 执行，图形题的等价复算不能覆盖 ggplot2 接口。开放题为题面、提示与 rubric 的静态校核。

## 教学解释修订

- [线性模型讲解](../content/r/05_lm_anova/_lesson.md)和 [APA 示例](../content/r/06_mixed_apa/_lesson.md)沿用各自练习的原始数据。独立样本 t 题根据实际 p 值选择报告形式。题目仍要求输出 `t(8) = 5.46, p < .001`。
- [GLM 讲解](../content/r/07_glm/_lesson.md)区分通用 McFadden 对数似然定义和本题个体 Bernoulli 数据可用的偏差比写法。AIC 比较使用相同响应和观测、兼容似然。固定样例答案仍是 13.10 和 0.18。
- [生存分析讲解](../content/r/11_survival/_lesson.md)区分任职时长的业务校验与 R 右删失时间坐标。Cox 的 HR 是模型中的瞬时风险比，因果解释需要研究设计支持。
- [中介讲解](../content/r/16_mediation/_lesson.md)及开放题分别考查直接、间接效应和不确定性。直接效应未达到显著阈值不能证明它为零。比较条件间接效应时，核对对比或适用的调节中介指数及其区间。开放题的等价表述按 rubric 静态校核。

本次仅修订讲解、提示和部分开放题的推断口径。题目原有数值样例、运行题期望输出、模式和难度不变。

## 01_vectors_and_basics

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_hello_world](../content/r/01_vectors_and_basics/01_hello_world.yaml) | `Hello, World!`。容许逗号后的普通空格差异及首尾普通空格。精确保留一行，拒绝 print 前缀与引号 | R 真机 |
| [02_vector_sum](../content/r/01_vectors_and_basics/02_vector_sum.yaml) | `15`。总和。容许十进制等值、行内空格与 R 标量前缀 | R 真机 |
| [03_vector_ops](../content/r/01_vectors_and_basics/03_vector_ops.yaml) | `[1] 30 ⏎ [1] 40 50 ⏎ [1]  100  400  900 1600 2500`。明确三个结果各占一行。保持顺序和每行字段数 | R 真机 |
| [04_vector_names](../content/r/01_vectors_and_basics/04_vector_names.yaml) | `Bob ⏎  92`。接受带 Bob 标签的命名向量或未命名分数。拒绝错误标签 | R 真机 |
| [05_vector_filter](../content/r/01_vectors_and_basics/05_vector_filter.yaml) | `[1] 15 22 17`。接受向量及正确的 print 续行下标。保留 15、22、17 的顺序 | R 真机 |

## 02_logic_and_summary

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_mean](../content/r/02_logic_and_summary/01_mean.yaml) | `87.6`。平均分。容许 87.60 等精确等值格式 | R 真机 |
| [02_argmax](../content/r/02_logic_and_summary/02_argmax.yaml) | `3`。考查 1 基下标。拒绝最大分数 91 | R 真机 |
| [03_count_above](../content/r/02_logic_and_summary/03_count_above.yaml) | `7`。包含恰好 60 分。拒绝把及格线写成严格大于 | R 真机 |
| [04_median_range](../content/r/02_logic_and_summary/04_median_range.yaml) | `[1] 25 ⏎ [1] 23`。中位数与极差各占一行。保持顺序 | R 真机 |
| [05_ifelse_vector](../content/r/02_logic_and_summary/05_ifelse_vector.yaml) | `[1] "Fail" "Pass" "Fail" "Pass" "Pass"`。接受 print 引号、正确续行下标或 cat 分隔。保留大小写和顺序 | R 真机 |

## 02b_dataframe

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_make_df](../content/r/02b_dataframe/01_make_df.yaml) | `4`。数据框的行数 | R 真机 |
| [02_filter_rows](../content/r/02b_dataframe/02_filter_rows.yaml) | `Alice ⏎ Cathy`。保留两行及原记录顺序 | R 真机 |
| [03_col_mean](../content/r/02b_dataframe/03_col_mean.yaml) | `78.75`。单列均值。接受等值小数格式 | R 真机 |
| [04_apply_rowsum](../content/r/02b_dataframe/04_apply_rowsum.yaml) | `22 26 30`。比较逐行求和的三个结果。按一行三个字段校验 | R 真机 |
| [05_add_column](../content/r/02b_dataframe/05_add_column.yaml) | `3`。大于等于 60 的计数 | R 真机 |

## 03_dplyr

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_filter](../content/r/03_dplyr/01_filter.yaml) | `Alice ⏎ Bob ⏎ David ⏎ Eve`。按原顺序各占一行。用 base R 逻辑索引复算 | 等价复算 |
| [02_select](../content/r/03_dplyr/02_select.yaml) | `2`。列数为 2。用 base R 子集复算 | 等价复算 |
| [03_mutate](../content/r/03_dplyr/03_mutate.yaml) | `3`。新列及格数。用 base R transform 复算 | 等价复算 |
| [04_arrange](../content/r/03_dplyr/04_arrange.yaml) | `Eve ⏎ Bob ⏎ David ⏎ Alice ⏎ Cathy`。五个名字按成绩降序。用 base R order 复算 | 等价复算 |
| [05_groupby_summarize](../content/r/03_dplyr/05_groupby_summarize.yaml) | `A 86 ⏎ B 90`。班名和均值须逐行对应。用 aggregate 复算 | 等价复算 |

## 04_ggplot

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_scatter](../content/r/04_ggplot/01_scatter.yaml) | `95`。最大分，绘图文件不参与自动判题。以 base R 散点图复核 | 等价复算 |
| [02_bar](../content/r/04_ggplot/02_bar.yaml) | `50`。人数合计，绘图文件不参与自动判题。以 base R 柱图复核 | 等价复算 |
| [03_color](../content/r/04_ggplot/03_color.yaml) | `2`。班数，文件和颜色映射不参与自动判题。以 base R 着色复核 | 等价复算 |
| [04_boxplot](../content/r/04_ggplot/04_boxplot.yaml) | `8.5`。A 班 IQR，绘图文件不参与自动判题。以 base R 箱线图复核 | 等价复算 |
| [05_ggsave_dpi](../content/r/04_ggplot/05_ggsave_dpi.yaml) | `100`。销量合计，文件和 dpi、宽、高不参与自动判题。以 base R PNG 设备复核 | 等价复算 |

## 05_lm_anova

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_lm_coef](../content/r/05_lm_anova/01_lm_coef.yaml) | `0.8`。接受 coef() 返回的 x 命名系数。0.80 与 0.8 同值 | R 真机 |
| [02_lm_r2](../content/r/05_lm_anova/02_lm_r2.yaml) | `0.727`。题面由 0.711 修正为 0.727 | R 真机 |
| [03_anova_p](../content/r/05_lm_anova/03_anova_p.yaml) | `0.00016`。题面和保留位数提示修正。接受 1.6e-04 | R 真机 |
| [04_tukey](../content/r/05_lm_anova/04_tukey.yaml) | `2`。按 Tukey 调整后 p 值计数 | R 真机 |
| [05_multivar](../content/r/05_lm_anova/05_multivar.yaml) | `0.966`。比较调整后 R²。保持 3 位舍入结果 | R 真机 |

## 06_mixed_apa

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_lmer_fixef](../content/r/06_mixed_apa/01_lmer_fixef.yaml) | `5`。去掉无残差退化，修正题面固定斜率为 5。用 nlme::lme 复算 | 等价复算 |
| [02_tidy_coef](../content/r/06_mixed_apa/02_tidy_coef.yaml) | `4`。用 base R lm 的系数矩阵复算行数 | 等价复算 |
| [03_cohens_d](../content/r/06_mixed_apa/03_cohens_d.yaml) | `2.35`。题面修正为 2.35。用合并组内标准差公式复算 | 等价复算 |
| [04_eta_squared](../content/r/06_mixed_apa/04_eta_squared.yaml) | `0.77`。题面修正为 0.77。用组间平方和占比复算 | 等价复算 |
| [05_apa_t](../content/r/06_mixed_apa/05_apa_t.yaml) | `t(8) = 5.46, p < .001`。明确等方差双侧检验。题面修正为 5.46。保留 df、p 比较符和阈值 | R 真机 |
| [06_interpret_output](../content/r/06_mixed_apa/06_interpret_output.yaml) | 基线和系数解释。评分承认经验判断，正式推断需自由度或检验方法 | 开放题静态校核 |

## 07_glm

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_logistic_coef](../content/r/07_glm/01_logistic_coef.yaml) | `-0.30`。更换两个交叉样本的结局以避免完全分离。接受 years 标签 | R 真机 |
| [02_odds_ratio](../content/r/07_glm/02_odds_ratio.yaml) | `0.74`。与同一数据一致。解释为离职胜算比 | R 真机 |
| [03_aic](../content/r/07_glm/03_aic.yaml) | `13.10`。与同一数据一致。13.1 与 13.10 同值 | R 真机 |
| [04_predict_prob](../content/r/07_glm/04_predict_prob.yaml) | `0.50`。与同一数据一致。核对 response 概率，接受预测值的行名 1 | R 真机 |
| [05_pseudo_r2](../content/r/07_glm/05_pseudo_r2.yaml) | `0.18`。与同一数据一致。按残差偏差及空模型偏差计算 | R 真机 |

## 08_tidyr

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_pivot_longer](../content/r/08_tidyr/01_pivot_longer.yaml) | `6`。用 base R reshape 复算长表行数 | 等价复算 |
| [02_pivot_wider](../content/r/08_tidyr/02_pivot_wider.yaml) | `4`。用 base R reshape 复算宽表列数 | 等价复算 |
| [03_separate](../content/r/08_tidyr/03_separate.yaml) | `HR`。用 strsplit 复算。接受 print 的字符串引号 | 等价复算 |
| [04_long_groupby](../content/r/08_tidyr/04_long_groupby.yaml) | `253`。用 base R 转长后按名求和复算 | 等价复算 |
| [05_starts_with](../content/r/08_tidyr/05_starts_with.yaml) | `4`。用 base R 按 score_ 选列再转长复算 | 等价复算 |

## 09_purrr_map

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_map_sqrt](../content/r/09_purrr_map/01_map_sqrt.yaml) | `1 2 3 4 5`。用 vapply 复算。顺序固定 | 等价复算 |
| [02_map2](../content/r/09_purrr_map/02_map2.yaml) | `11 22 33 44`。用 mapply 复算。逐对加法，顺序固定 | 等价复算 |
| [03_reduce](../content/r/09_purrr_map/03_reduce.yaml) | `55`。用 Reduce 复算 | 等价复算 |
| [04_keep](../content/r/09_purrr_map/04_keep.yaml) | `2 4 6 8 10`。用 Filter 复算。保留偶数顺序 | 等价复算 |
| [05_split_model](../content/r/09_purrr_map/05_split_model.yaml) | `2`。按班拟合后提取两个 R²。用 split 和 lapply 复算 | 等价复算 |

## 10_stringr_lubridate

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_str_upper](../content/r/10_stringr_lubridate/01_str_upper.yaml) | `ALICE BOB CATHY`。用 toupper 复算。接受 print 引号和向量续行 | 等价复算 |
| [02_str_replace](../content/r/10_stringr_lubridate/02_str_replace.yaml) | `Phone: ***-****-****`。用 gsub 复算。保持掩码分组和字符串内容 | 等价复算 |
| [03_ymd_month](../content/r/10_stringr_lubridate/03_ymd_month.yaml) | `5`。用 as.Date 和 format 复算 | 等价复算 |
| [04_date_diff](../content/r/10_stringr_lubridate/04_date_diff.yaml) | `865`。用 base R Date 相减复算 | 等价复算 |
| [05_str_detect](../content/r/10_stringr_lubridate/05_str_detect.yaml) | `apple banana grape`。用 grepl 复算。接受 print 字符向量，保留顺序 | 等价复算 |
| [06_date_parsing](../content/r/10_stringr_lubridate/06_date_parsing.yaml) | `2024-03-15 ⏎ 2024-04-17 ⏎ 2024-05-19`。改用不同日期检验原顺序。提示 format 后逐行输出。用 base R as.Date 复算 | 等价复算 |

## 11_survival

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_surv_obj](../content/r/11_survival/01_surv_obj.yaml) | `4`。提示用实际 Surv 对象的 status 列计数 | R 真机 |
| [02_survfit_median](../content/r/11_survival/02_survfit_median.yaml) | `15`。修正为 Kaplan–Meier 平台中点 15。兼容 median 与 50% 标签 | R 真机 |
| [03_logrank](../content/r/11_survival/03_logrank.yaml) | `0.94`。用卡方右尾概率。接受 `print(sprintf(...))` 显示的单个等值数，仍核对两位小数结果。 | R 真机 |
| [04_cox_hr](../content/r/11_survival/04_cox_hr.yaml) | `0.11`。用 Cox 模型的系数指数复算。支持 years 标签 | R 真机 |
| [05_cox_multivar](../content/r/11_survival/05_cox_multivar.yaml) | `2`。Cox 模型中两个系数 | R 真机 |

## 12_clustering

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_kmeans_basic](../content/r/12_clustering/01_kmeans_basic.yaml) | `3 3`。接受 table() 两簇表头。数量和顺序保留 | R 真机 |
| [02_scale_first](../content/r/12_clustering/02_scale_first.yaml) | `3 3`。标准化后簇大小。支持两簇表头 | R 真机 |
| [03_cluster_size](../content/r/12_clustering/03_cluster_size.yaml) | `0.19`。WSS 依题指定保留两位小数 | R 真机 |
| [04_hclust](../content/r/12_clustering/04_hclust.yaml) | `3 3`。兼容 cutree 后 table() 的两簇表头 | R 真机 |
| [05_silhouette](../content/r/12_clustering/05_silhouette.yaml) | `0.89`。修正总体平均 silhouette 为 0.89 | R 真机 |

## 13_rmarkdown

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_write_rmd](../content/r/13_rmarkdown/01_write_rmd.yaml) | `28`。原题问字符数但要求输出 TRUE，现以正确字符数为准，明示换行口径 | R 真机 |
| [02_count_chunks](../content/r/13_rmarkdown/02_count_chunks.yaml) | `3`。固定文本中 3 个代码块 | R 真机 |
| [03_knit_expand](../content/r/13_rmarkdown/03_knit_expand.yaml) | `Hello, World!`。用 base R 字符串替换验证输出。兼容 print 引号 | 等价复算 |
| [04_yaml_extract](../content/r/13_rmarkdown/04_yaml_extract.yaml) | `员工流失分析`。验证 Unicode 标题提取，兼容 print 引号 | R 真机 |
| [05_render_concept](../content/r/13_rmarkdown/05_render_concept.yaml) | `3`。区分一级与二级标题 | R 真机 |

## 14_real_world_data

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_missing](../content/r/14_real_world_data/01_missing.yaml) | `1`。缺失数 | R 真机 |
| [02_dedup](../content/r/14_real_world_data/02_dedup.yaml) | `8`。完全重复整行去除后的行数 | R 真机 |
| [03_clean_dept](../content/r/14_real_world_data/03_clean_dept.yaml) | `engineering ⏎ hr ⏎ sales`。明确输出有序的部门名。拒绝只交部门总数 | R 真机 |
| [04_group_avg](../content/r/14_real_world_data/04_group_avg.yaml) | `engineering: 2 ⏎ hr: 3.5 ⏎ sales: 4.33`。接受 2 与 2.00 等等值格式。保留冒号和部门顺序 | R 真机 |
| [05_outlier_detect](../content/r/14_real_world_data/05_outlier_detect.yaml) | `9`。按 IQR 界限计算留下的行数 | R 真机 |

## 14_sem_basics

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_sem_concept](../content/r/14_sem_basics/01_sem_concept.yaml) | 路径含义避免默认作因果解释 | 开放题静态校核 |
| [02_lavaan_syntax](../content/r/14_sem_basics/02_lavaan_syntax.yaml) | 核对两个测量关系和领导关系指向敬业度的回归方向 | 开放题静态校核 |
| [03_fit_indices](../content/r/14_sem_basics/03_fit_indices.yaml) | 核对四指标与综合判断，卡方含样本量敏感性 | 开放题静态校核 |
| [04_path_diagram](../content/r/14_sem_basics/04_path_diagram.yaml) | 核对三个潜变量、观测题项、方向与中介角色 | 开放题静态校核 |
| [05_sem_model_fit](../content/r/14_sem_basics/05_sem_model_fit.yaml) | 用起始代码的合成数据代替找不到的 CSV，接受 fitMeasures() 提取指标 | 开放题静态校核 |

## 15_cfa

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_alpha_concept](../content/r/15_cfa/01_alpha_concept.yaml) | 核对内部一致性、0.85、经验阈值、过度重复 | 开放题静态校核 |
| [02_cfa_concept](../content/r/15_cfa/02_cfa_concept.yaml) | 核对探索与验证区别，强调独立样本验证 | 开放题静态校核 |
| [03_cfa_interpret](../content/r/15_cfa/03_cfa_interpret.yaml) | 核对九个载荷范围与综合拟合指标 | 开放题静态校核 |
| [04_model_comparison](../content/r/15_cfa/04_model_comparison.yaml) | 要求核实差异检验前提。三维可以相关，避免强制独立 | 开放题静态校核 |
| [05_modification_indices](../content/r/15_cfa/05_modification_indices.yaml) | 加入 lavaan 示例数据、明确可复现拟合和 MI 的近似解释 | 开放题静态校核 |

## 16_mediation

| 题目 | 期望输出或判分要点 | 验证 |
|---|---|---|
| [01_mediation_concept](../content/r/16_mediation/01_mediation_concept.yaml) | 核对直接/间接路径及 HR 例子 | 开放题静态校核 |
| [02_bootstrap_test](../content/r/16_mediation/02_bootstrap_test.yaml) | 核对重复有放回抽样和不包含 0 的区间 | 开放题静态校核 |
| [03_report_mediation](../content/r/16_mediation/03_report_mediation.yaml) | 修正直接效应未显著的评分，不要求宣称完全中介 | 开放题静态校核 |
| [04_moderated_mediation](../content/r/16_mediation/04_moderated_mediation.yaml) | 核对条件间接效应、调节位置及报告 | 开放题静态校核 |
| [05_explain_mediation](../content/r/16_mediation/05_explain_mediation.yaml) | 直接和间接效应皆显著，按题意解释部分中介 | 开放题静态校核 |
