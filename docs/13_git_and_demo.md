# 配置记录与本机演示验收

## 一、安装（Windows PowerShell）

在含manage.py的目录执行：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_week7
.\.venv\Scripts\python.exe manage.py runserver
```

浏览器打开 http://127.0.0.1:8000/login/ 。演示教师teacher01 / Teacher#2026；学生student01、student02 / Student#2026，仅限本地。不要把演示账号用于公开服务。无需复制旧虚拟环境。本包不带数据库和上传文件；若升级已有项目，先备份db.sqlite3和media，再迁移，不能覆盖原有数据。

## 二、建议演示顺序

1. 教师登录，在软件工程实践课程创建并发布作业，允许TXT，截止时间选未来。
2. student01上传samples/answer_a.txt；student02上传samples/answer_b.txt。
3. 教师作业详情新建并执行查重，观察两人信息、解析状态和高相似度提醒。
4. student02再上传samples/answer_c.txt，教师新建另一任务，比较结果；原任务不应改变。
5. 验证学生无法调用教师报告接口，错误阈值被拒绝，上传失败不增加版本。
6. 点击课程成员标签页，在手机尺寸查看界面。测试人记录实际结果和截图，不预填“通过”。

## 三、真实Git记录

原始压缩包仅有提交f810f37（Week 7 complete）。本包不带.git，不伪造李慧嫣/许丽娜的提交。
推荐把本次源码合并到原仓库的新分支（备份后操作），不要复制覆盖.git、数据库或media。组员审查并理解后各自提交自己实际完成或审查修改的文件。

```powershell
git switch -c iteration-1-week9
git status
git diff
# 逐个git add需要提交的源码/测试/文档，再以真实身份git commit
git log --date=iso --pretty=format:"%h | %ad | %an | %s"
```

由李慧嫣统筹验收清单、许丽娜复测；再交换角色交叉检查。这是建议分工，不代表已经发生。两人保留真实提交记录、测试人和测试日期后再形成检查点3正式交付。
