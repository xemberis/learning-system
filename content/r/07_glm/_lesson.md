# GLM：广义线性模型

## 这一节学什么

`lm()` 处理的是**连续的数值因变量**——比如预测工资。但很多实际问题的因变量是**类别**：
- 员工**会不会**离职（0/1）—— 二分类
- 员工**得几次**警告（0, 1, 2, 3...）—— 计数

这种情况要用 **GLM（广义线性模型）**：

```r
fit <- glm(y ~ x, data = df, family = binomial)   # 逻辑回归
fit <- glm(y ~ x, data = df, family = poisson)     # 泊松回归
```

`family` 决定 GLM 的"类型"。

## 逻辑回归（最常用）

预测员工是否离职：

```r
df <- data.frame(
  leave = c(0, 1, 0, 1, 0, 1, 1, 0),    # 是否离职（0/1）
  years = c(10, 1, 8, 2, 7, 1, 9, 2)     # 工龄
)
fit <- glm(leave ~ years, data = df, family = binomial)
summary(fit)
```

输出系数在 log odds 尺度。此例工龄系数为负，表示工龄较长的员工在模型中的拟合离职胜算较低。

## 提取关键数字

```r
coef(fit)                # 系数（log odds 尺度）
exp(coef(fit)[["years"]]) # 工龄每增加一年对应的胜算比（OR）
confint(fit)              # 置信区间
predict(fit, type = "response")   # 预测概率（0-1）
```

在这个 logit 模型中，斜率取指数得到 **OR**。例如 OR = 0.5 表示 x 每增加 1，在其他变量固定时，拟合离职胜算变为原来的一半。胜算是离职概率除以不离职概率。截距取指数得到预测变量位于基准值时的胜算。

## family 速查

| 因变量 | family | 用途 |
|---|---|---|
| 0/1 二分类或分组成功/失败计数 | `binomial` | 离职/通过/购买 |
| 计数（≥0 整数） | `poisson` | 缺勤次数、警告次数 |
| 连续（正态误差） | `gaussian`（恒等链接） | 与 lm 对应 |
| 成功比例，允许额外离散 | `quasibinomial` | 例如各部门响应比例，已知分母时应保留 |

## 模型评估：AIC 与 deviance

```r
AIC(fit)               # 同一响应和观测、兼容似然下，候选模型中越小越好
fit$deviance           # 残差偏差：相对饱和模型衡量拟合差距
fit$null.deviance       # 空模型偏差
```

带似然的模型可以用 **McFadden 伪 R²** 比较拟合模型与空模型。两者须基于相同观测、相同响应和兼容似然。以下空模型针对本例没有权重或 offset 的个体二项回归。

```r
null_fit <- glm(leave ~ 1, data = model.frame(fit), family = binomial)
1 - as.numeric(logLik(fit)) / as.numeric(logLik(null_fit))
```

当前数据每行是一个 0/1 结果，即 Bernoulli 观测。饱和模型的对数似然为零，因此本题也可用 `1 - fit$deviance / fit$null.deviance`。分组二项模型要区分二者。例如两组各 10 人，分别发生 4 和 6 次事件。按完整分组二项似然计算，McFadden 值约 0.1271，偏差比写法却得到 1。

## 多变量 + 类别预测变量

```r
fit <- glm(leave ~ years + age + gender + dept, data = df, family = binomial)
```

R 自动把 factor 列编成虚拟变量。

## 预测新数据

```r
new_df <- data.frame(years = c(3, 8))
predict(fit, new_df, type = "response")   # 概率
predict(fit, new_df, type = "link")       # log odds（默认）
```

`type = "response"` 给概率（0-1），`type = "link"` 给 logit。

## 常见错误

1. **忘 family**：`glm(y ~ x)` 默认 `gaussian`（等于 lm），二分类会出大错
2. **二分类 y 不是 0/1 或 factor**：必须是 0/1 或者 2 个水平的 factor
3. **OR 没 exp**：报告时给 `coef` 而非 `exp(coef)` —— 业务读不懂
4. **小样本下 GLM 收敛失败**：完美分离时模型给警告——加正则化或简化模型

## 现在做练习

5 道题：逻辑回归系数、OR、AIC、预测概率、McFadden's R²。
