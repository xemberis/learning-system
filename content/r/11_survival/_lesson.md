# 生存分析（survival）

## 生存分析在 PA 里的用法

PA 里 **"留任时间"** 是核心问题——员工平均待多久？什么因素让人离职更快？

普通 `lm` 处理不好这种问题，因为：
- 数据有 **右删失（right censoring）**：分析时还在职的人只观察到了截至随访结束仍在职
- 输出的不是"是否离职"，是"多久离职"

**生存分析** 专门处理这种数据。R 用 `survival` 包。

```r
library(survival)
```

## Surv() 对象：生存数据的格式

```r
df <- data.frame(
  time = c(12, 24, 8, 36, 5, 18),       # 留任月数
  event = c(1, 0, 1, 0, 1, 1)            # 1=离职, 0=右删失（随访结束时还在职）
)

s <- Surv(df$time, df$event)
print(s)
# 12   24+   8  36+   5  18
# +号表示右删失
```

## Kaplan-Meier 曲线

Kaplan–Meier 曲线估计到某个时点仍未离职的概率。解释曲线时通常需要假定删失与事件时间独立，比较分组时应考虑组内的删失机制。

```r
fit <- survfit(Surv(time, event) ~ 1, data = df)
summary(fit)
plot(fit)
```

`~ 1` 表示不分组（整体）。要分组比较：

```r
fit <- survfit(Surv(time, event) ~ dept, data = df)
plot(fit, col = c("red","blue"))
```

## Log-rank 检验：两组生存曲线是否不同

```r
test <- survdiff(Surv(time, event) ~ dept, data = df)
# 输出 chi-square 和 p
```

## Cox 比例风险模型（最常用）

```r
fit <- coxph(Surv(time, event) ~ years + age + dept, data = df)
summary(fit)
```

输出 **HR（hazard ratio）**：在比例风险模型中，其他变量固定时，预测变量每增加 1 单位，HR = 1.5 表示在仍未离职的人中，拟合的离职瞬时风险为原来的 1.5 倍。累计离职概率需要另行估计。

```r
exp(coef(fit))     # HR
confint(fit)        # 系数置信区间（log HR）
```

## 中位生存时间

```r
fit <- survfit(Surv(time, event) ~ 1, data = df)
summary(fit)$table     # 包含 median 等
```

如果整个观察期内拟合曲线都未降到 0.5，中位时间无法由当前数据估计。

## 实战：HR 解读

| HR | 意义 |
|---|---|
| HR > 1 | 拟合的离职瞬时风险较高 |
| HR = 1 | 两个比较值的拟合瞬时风险相同 |
| HR < 1 | 拟合的离职瞬时风险较低 |

另报告置信区间来反映估计的不确定性。是否能做因果解释取决于研究设计和识别条件。

## 常见错误

1. **event 写反**：本例 1 表示离职事件，0 表示右删失。写反会改变所分析的事件。
2. **混淆任职时长和时间坐标**：任职时长应非负，异常负值要核对起点和数据。右删失的 Surv 对象可以表示零或负时间坐标；使用时要明确时间原点。
3. **Cox 假设违反**：比例风险假设要求 HR 不随时间变（用 `cox.zph` 检查）
4. **多变量共线性**：变量互相高相关时 HR 估计不稳

## 现在做练习

5 道题：构造 Surv 对象、survfit 中位数、log-rank 检验 p 值、Cox 模型 HR、Cox 多变量。
