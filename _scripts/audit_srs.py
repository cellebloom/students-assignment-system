
import io, sys

text = io.open(sys.argv[1], encoding="utf-8").read()

checks = [
    ("1.1 编写目的", "1.1 编写目的" in text),
    ("1.2 项目背景与范围", "1.2 项目背景与范围" in text),
    ("1.3 术语与缩写", "1.3 术语与缩写" in text),
    ("2.1 用户角色", "2.1 用户角色" in text),
    ("2.2 运行环境", "2.2 运行环境" in text),
    ("2.3 约束与假设", "2.3 约束与假设" in text),
    ("3. 功能需求", "## 3. 功能需求" in text),
    ("4.1 安全性 NFR01", "4.1 安全性（NFR01）" in text),
    ("4.2 性能 NFR02", "4.2 性能（NFR02）" in text),
    ("4.3 可靠性 NFR03", "4.3 可靠性（NFR03）" in text),
    ("4.4 可维护性 NFR06/NFR08", "4.4 可维护性与可追溯性（NFR06、NFR08）" in text),
    ("5. 业务规则", "## 5. 业务规则与数据约束" in text),
    ("6. 需求追踪矩阵", "## 6. 需求追踪矩阵" in text),
    ("术语: 提交主体", "提交主体" in text),
    ("术语: 提交版本", "提交版本" in text),
    ("术语: 查重任务", "查重任务" in text),
    ("术语: 应交名单快照", "应交名单快照" in text),
    ("角色: 教师", "教师" in text),
    ("角色: 学生", "学生" in text),
    ("角色: 管理员", "管理员" in text),
    ("角色: 助教", "助教" in text),
    ("NFR01 越权防护", "越权防护" in text),
    ("NFR01 CSRF", "CSRF" in text),
    ("NFR01 密码", "密码" in text),
    ("NFR02 分页加载", "分页加载" in text),
    ("NFR03 SHA-256", "SHA-256" in text),
    ("NFR03 失败任务状态", "失败" in text),
    ("NFR08 操作日志", "操作日志" in text),
    ("NFR08 算法参数快照", "算法参数快照" in text),
    ("规则 DBR02", "DBR02" in text),
    ("规则 DBR04", "DBR04" in text),
    ("规则 版本不可覆盖", "不可覆盖" in text),
    ("规则 成员移出不级联删除", "级联删除" in text),
    ("矩阵列: 对应 API 接口", "对应 API 接口" in text),
    ("矩阵列: 对应数据库表", "对应数据库表" in text),
]
bad = [n for n, ok in checks if not ok]
for n, ok in checks:
    print(("PASS " if ok else "FAIL ") + n)
print("\n%d/%d passed" % (len(checks) - len(bad), len(checks)))

# field-label check against the user's exact template wording
labels = ["需求编号", "需求名称", "涉及角色", "角色", "前置条件", "基本流程", "异常流程"]
print("\nfield label counts:")
for lb in labels:
    print("  %-8s %d" % (lb, text.count("| " + lb + " |")))
