# 混合效应模型 + APA 报告 + 效应量

## 这一节学什么

People Analytics 论文里你会看到的高级统计：

1. **混合效应模型** `lme4::lmer()` —— 处理嵌套数据（员工 in 部门）
2. **效应量** `effectsize::cohens_d()` —— 不光看 p 值还要看效应大小
3. **APA 格式报告** —— 论文标准化

## 混合效应模型（lme4）

经典场景：100 个员工分布在 10 个部门，同部门员工的绩效可能相关。普通 lm 的常规标准误依赖误差独立等条件。忽略聚类会影响标准误，影响方向取决于预测变量和组内相关结构。

```r
library(lme4)

# 固定效应：years 影响绩效
# 随机效应：部门有自己的"基线"
model <- lmer(score ~ years + (1 | dept), data = df)
summary(model)
```

公式 `(1 | dept)` 读作 "每个 dept 自己一个截距（随机变化的基线）"。

## 提关键数字

```r
fixef(model)     # 固定效应系数
ranef(model)     # 随机效应（每个 dept 的偏差）
VarCorr(model)   # 随机效应的方差结构
```

## 效应量：报告时**必给**

p 值告诉你"是否显著"，**效应量**告诉你"差距多大"。

### Cohen's d（两组均值差）

```r
library(effectsize)
cohens_d(score ~ class, data = df_two_groups)
# 经验：|d|≈0.2 小、0.5 中、0.8 大
```

### eta²（ANOVA 的效应量）

```r
library(effectsize)
fit <- aov(score ~ class, data = df)
eta_squared(fit, partial = FALSE)
# 效应大小结合领域、测量单位和研究问题解释
```

### r²（回归的效应量）

直接 `summary(lm(...))$r.squared` 即可——R² 本身就是效应量。

## broom 包：把模型结果变成 tidy 数据框

```r
library(broom)
fit <- lm(y ~ x, data = df)
tidy(fit)        # 系数表（数据框）
glance(fit)      # 模型水平统计（R² 等）
augment(fit)     # 原数据 + 拟合值 + 残差
```

特别适合配合 dplyr/ggplot2 做"批量建模"。

## APA 格式报告

下面用本节练习里的训练组和对照组，同一组数据生成描述统计、等方差的独立样本双侧 t 检验和合并标准差口径的 Cohen's d。

```r
a <- c(78, 82, 75, 80, 88)
b <- c(65, 68, 62, 70, 60)
tt <- t.test(a, b, var.equal = TRUE, alternative = "two.sided")
df <- tt$parameter
pooled_sd <- sqrt(((length(a) - 1) * var(a) + (length(b) - 1) * var(b)) / df)
d <- (mean(a) - mean(b)) / pooled_sd
p_text <- if (tt$p.value < .001) "p < .001" else paste("p =", sub("^0", "", sprintf("%.3f", tt$p.value)))
cat(sprintf("t(%d) = %.2f, %s, d = %.2f\n", df, tt$statistic, p_text, d))
```

> 训练组（M = 80.6, SD = 4.88）的均值高于对照组（M = 65.0, SD = 4.12），t(8) = 5.46, p < .001, d = 3.45。

线性回归，沿用上一节的 x、y 示例：

> x 的拟合斜率为 b = 0.80，SE = 0.28，t(3) = 2.83，p = .066。以 .05 为阈值，斜率未达显著。样本 R² = .727。

ANOVA，沿用上一节的三班成绩：

> 总体检验显示班级均值有差异，F(2, 12) = 19.75，p < .001，η² = .77。具体组对由事后比较判断。

## 报告时的 4 个数字

根据采用的检验和期刊要求选择适用的统计量。上面的检验可报告这些信息：

1. **检验统计量**（t / F / χ² / r）
2. **自由度**（df 或 (df1, df2)）
3. **p 值**
4. **效应量**

## 常见错误

1. **忽略聚类**：先核对观测结构，再选择混合模型或适当的标准误方法。只有两个部门的练习用于读固定系数，部门间方差很难据此精确估计。
2. **报告只给 p 没给效应量**：审稿人最常 reject 理由之一
3. **把 lmer 摘要的 t 值直接当显著结论**：默认固定效应表通常不提供分母自由度和 p 值。可按设计选用合适的区间、模型比较或 lmerTest 提供的自由度近似。
4. **factor 没设参照水平**：哪个类别是基线很重要——影响系数解读

## 现在做练习

5 道题：lmer 固定效应、tidy 提系数、Cohen's d、eta²、APA 风格 t 报告。
