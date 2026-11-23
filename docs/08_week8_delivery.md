# 第8周交付说明

本说明优先于第7周README及旧设计文档中的实现状态。第7周文档保留作为历史记录。

## 本次实现

- T16：独立查重服务层，jieba分词、TF-IDF和余弦相似度；教师新建任务时固定每名学生最新有效版本；结果写入数据库。
- 支持UTF-8 TXT/MD、DOCX正文和表格、文字型PDF。不支持旧DOC、ZIP内容解析、扫描件OCR及互联网答案搜索；上传支持的格式不等于查重支持的格式。
- 教师作业详情页提供阈值、新建并执行、查看最近结果入口；结果当前以版本ID标识，学生姓名展示及人工复核留待下一轮。
- T17：新增12项正式测试，保留第7周53项接口、17项页面回归检查。
- 新增3张表及迁移。接口：作业下plagiarism-tasks/创建和最近列表；任务详情、run/执行、results/结果。

## 安装与验证（Windows）

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

通过后台建立教师、学生、课程，或者运行 `python manage.py seed_week7` 加载本地演示账号（密码见命令源码，仅用于本地）。教师发布作业，两名学生各上传一份文字文档，再由教师执行查重。

```powershell
coverage run --source=apps.plagiarism manage.py test apps.plagiarism
coverage report
python _scripts/smoke_check.py
python _scripts/page_check.py
```

## 能力边界与待办

同步小班处理：每次2—100名学生，每份10MB、10万字符以内，PDF最多100页；大规模及性能指标尚未验证。不引入Celery、Redis或微服务。
阈值默认0.8只是可配置提醒值，不是经实验校准的抄袭判定标准。模板/题干相同可能提高相似度，教师必须复核。
本次实际验证环境为Python 3.12/Linux；项目目标Python 3.11/Windows仍需组员本机复测。PostgreSQL未验证。
未完成评分、人工复核、整站覆盖率、正式安全扫描、浏览器交互验收；不能宣称检查点3全部完成。
不伪造两位组员历史提交；源码中的变更需组员理解后按真实作者提交。

## 缺陷及待验证记录

|编号|问题|状态|处理/验证|
|---|---|---|---|
|W8-01|解析失败易被误认为低相似度|已处理|逐文件failed状态；不足2份任务失败，测试覆盖|
|W8-02|重复执行产生重复结果|已处理|pending原子状态抢占；重复执行409，测试覆盖|
|W8-03|进程退出可能留下running任务|已知限制|教师新建任务重试；后续补超时恢复|
|W8-04|报告仅展示版本ID，不够直观|待完善|下一轮增加姓名、文件名及人工复核|
|W8-05|不同文档格式及真实浏览器尚未全面验收|待验证|组员使用真实PDF/DOCX、扫描件、损坏文件和手机浏览器验收|

AI负责实现草稿、自动检查、测试辅助；李慧嫣和许丽娜负责需求确认、真实样本验收、阈值实验、代码理解、复核及真实提交记录。该分工不代表上述人工验收已经发生。
