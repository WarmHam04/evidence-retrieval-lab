# 企业文档入库、三级权限 RLS 与混合检索演示

这里使用完全虚构的差旅、财务、研发及省/市/县三级机构制度验证检索系统的版本幂等、行级权限和多路排序行为。服务仅绑定回环地址 `127.0.0.1`，演示口令公开且仅用于一次性容器验收，请勿接入真实客户文档或暴露至公网。

## 离线查看

在浏览器打开 [replay.html](replay.html)，按身份切换查看六条基准查询的首位引用、版本号与正文片段。CI 联调时会逐项比对实时检索结果与页面内嵌快照，不一致即失败。

## 一键运行

需安装 Java 21、Maven 3.8+、Python 3.9+ 和支持 Compose v2 的 Docker。进入 `enterprise/` 目录执行：

```sh
sh run.sh --serve
```

脚本依次执行 Java 单元测试、启动隔离的 PostgreSQL 16（`pgvector`）与 RabbitMQ 4 容器、运行功能与权限冒烟验收（[smoke.py](smoke.py)）以及 60 篇多切片并发更新与乱序旧版拦截压测（[stress.py](stress.py)）。去掉 `--serve` 即执行与 GitHub Actions 完全一致的一次性验收并自动回收容器与数据卷。端口为 `18081`、`15432` 和 `15673`。

本机未启动 Docker 时，可在仓库 [Actions](https://github.com/WarmHam04/evidence-retrieval-lab/actions/workflows/test.yml) 下载 `synthetic-rankings` 构建产物，核对 `report.json`（逐条双路排名与融合分）和 `stress.json`（实测批次吞吐与环境参数）。

## 手工联调示例

```sh
# 1. 同一检索词下，普通员工与财务角色看到的候选集受 RLS 严格隔离
for role in staff finance; do
  curl -sG http://127.0.0.1:18081/search -H "Authorization: Bearer demo-$role" \
    --data-urlencode "q=差旅内部复核"
done

# 2. 模拟大模型生成未带 WHERE 条件的越权 SQL：验证默认拒绝、省市县三级继承与多角色并集
for role in no-claims county city prov city-auditor; do
  echo "=== $role ==="
  curl -s http://127.0.0.1:18081/unfiltered-sql -H "Authorization: Bearer demo-$role"
  echo
done

# 3. 异步提交新版本文档并轮询回执（当前数据库已存在 travel@2）
curl -s http://127.0.0.1:18081/documents -H 'Authorization: Bearer demo-admin' \
  -H 'Content-Type: application/json' \
  -d '{"key":"travel","revision":3,"audience":"staff","title":"费用说明","body":"行程申请请附电子凭证。"}'

curl -s http://127.0.0.1:18081/receipts/替换为返回的receipt -H 'Authorization: Bearer demo-admin'
curl -sG http://127.0.0.1:18081/search -H 'Authorization: Bearer demo-staff' \
  --data-urlencode 'q=电子凭证'
```

## 核心机制与工程边界

- **消息反压与版本幂等**。RabbitMQ 开启持久化消息、发布确认、手动 Ack 与 `prefetch=1` 反压。写入端在单事务内通过 `WHERE revisions.rev < excluded.rev` 拦截旧版本（`stale`）、识别同版本幂等重投（`duplicate`）与同版本异内容冲突（`conflict`），按最多 50 Chunks/批执行 JDBC 批处理；正文为 `null` 时作为墓碑删除切片并保留版本水位，防止迟到的旧消息复活已删文档。连续失败进入死信队列 `synthetic.documents.failed`。
- **省-市-县三级组织继承、物化视图与越权 SQL 阻断**。[schema.sql](schema.sql) 通过递归 CTE 构建权限物化视图 `role_scope_mv`（支持 `gd_prov → gz_city → th_county → staff` 三级纵向继承及 `gz_city,finance` 多角色权限并集）。查询端与写入端数据库账号分离，`chunks` 表对只读账号强制启用 RLS：当 `lab.roles` 为空时**默认拒绝（返回 0 行）**；即便上层（如 Text2SQL）执行完全不带 `WHERE` 过滤的 `SELECT ... FROM chunks`，数据库侧依然强制只返回当前身份可见范围内的记录。
- **双路并行混合检索**。数据库先过滤出可见切片并计算 `pgvector` 余弦相似度，Java 侧使用 `CompletableFuture` 并行计算中文二元组 BM25 排名与向量排名，再按 RRF（`k=60`）加连续短语匹配偏置合并排序。完整三阶段字段提权、标题 Shingle 与别名归一消融见仓库根目录 [ablation.py](../ablation.py)。
- **离线特征生成**。13 条基础虚构切片与查询向量由 `BAAI/bge-small-zh-v1.5` 离线编码保存在 `demo-vectors.json`；未预置向量的动态新文本自动降级走关键词通道。

```sh
python3 prepare_vectors.py /path/to/bge-small-zh-v1.5
```
