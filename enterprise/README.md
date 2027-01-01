# 企业文档检索演示

这里使用虚构的差旅、休假与研发文档验证检索系统的版本和权限行为。服务只在回环地址监听，令牌及数据库密码公开用于一次性演示。请勿接入真实文档或部署到公网。

## 离线查看

下载后在浏览器打开 [replay.html](replay.html)，按身份筛选六条问题。页面内嵌的首位引用、标题与片段来自固定测试集。后续联调会逐项比较实际返回值和快照，出现偏差时 CI 失败。

## 一键运行

安装 Java 21、Maven 3.8+、Python 3.9+ 和支持 Compose v2 的 Docker。进入此目录执行以下命令。

```sh
sh run.sh --serve
```

启动脚本先运行 Java 测试，然后创建独立的 PostgreSQL 16、pgvector 和 RabbitMQ 4 容器。测试完成后可手工查询。Ctrl-C 停止服务并回收本次运行的容器和数据卷。去掉 --serve 可执行与 CI 相同的验收。端口为 18081、15432 和 15673。

没有 Docker 时可在仓库的 [Actions](https://github.com/WarmHam04/evidence-retrieval-lab/actions/workflows/test.yml) 中打开成功的主分支运行并下载 synthetic-rankings，查看逐条返回的引用、正文、双路排名和融合分数。

## 演示顺序

```sh
# 同一个问题，普通用户与财务用户看到的候选集不同
for role in staff finance; do
  curl -sG http://127.0.0.1:18081/search -H "Authorization: Bearer demo-$role" \
    --data-urlencode "q=差旅内部复核"
done

# 更新文档并取得回执，当前演示数据库已经存在第 2 版
curl -s http://127.0.0.1:18081/documents -H 'Authorization: Bearer demo-admin' \
  -H 'Content-Type: application/json' \
  -d '{"key":"travel","revision":3,"audience":"staff","title":"费用说明","body":"行程申请请附电子凭证。"}'

# 将下方 ID 替换为返回的 receipt，等待 indexed 后再搜索
curl -s http://127.0.0.1:18081/receipts/ID -H 'Authorization: Bearer demo-admin'
curl -sG http://127.0.0.1:18081/search -H 'Authorization: Bearer demo-staff' \
  --data-urlencode 'q=电子凭证'
```

最后一条结果应包含 travel@3#1，表示第 3 版的第 1 个切片。删除时使用更高版本并将 body 设为 null。回执为 pending 时不能假设已写入。重复版本同内容返回 duplicate，异内容返回 conflict，旧版本返回 stale。

## 实现和取舍

- **异步更新**。管理员提交结构化文档。RabbitMQ 使用持久消息、发布确认、手动确认和 prefetch 1。写入器以单个事务完成版本判断、删除旧切片、分批写入和登记回执。每行一个切片，每批最多 50 条。只在提交后确认，失败重投一次，仍失败则进入 synthetic.documents.failed。死信需单独处理，其回执可能保持 pending。
- **访问范围**。演示令牌在服务端映射到一个角色。PostgreSQL 查询账户与写入账户分离。行级安全策略用递归 CTE 从 lab、finance 向上继承 staff，两个子部门互不可见。查询事务只写入当前事务有效的角色。演示账户不能替代正式身份认证。
- **混合检索**。数据库先限制可见行并计算 pgvector 余弦相似度。Java 使用 CompletableFuture 并行计算中文二元组 BM25 排名与向量排序，再用 RRF 常数 60 合并，对连续匹配加 0.001，最多返回八条。未参与通道排名为 0。演示扫描可见集合，适用于小规模回归。
- **向量来源**。13 条虚构文本及问题使用 BAAI/bge-small-zh-v1.5 的 512 维归一化 CLS 表示。模型推理与服务解耦。修改 fixtures.json 后可用本地模型重新生成向量。缺少预计算向量的内容仅走关键词通道。

```sh
# 在已有 torch 和 transformers 的 Python 环境执行
python3 prepare_vectors.py /path/to/bge-small-zh-v1.5
```

## 验收范围

[smoke.py](smoke.py) 覆盖修订、重复、乱序、删除后旧消息重投、角色继承、越权请求、跨批 51 行写入和改版收紧权限。六个查询用于逐条检查，规模不足以证明准确率提升或吞吐量。这里没有使用原单位数据，也没有声称复现原有的消息总线、在线模型、OCR 或生产环境。
