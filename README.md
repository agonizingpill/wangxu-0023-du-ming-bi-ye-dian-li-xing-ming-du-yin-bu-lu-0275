# 读名 · 毕业典礼姓名读音补录

青峦学院毕业礼在南厅分队上台。4 名司仪、场务和录音员过去按签到表找姓名，再用群聊传同学的读名录音。相同姓名会进错剪辑，录音许可变化难同步，舞台旁的播放单还可能跟彩排排序不同。读名把知情选择、台位、导师听校和定稿手卡串在一个纯后端中。示例姓名和声音均为合成数据。

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://127.0.0.1:18602/health
```

网关、后端、数据库分别绑定本机 18602、19602、18102。接口在 `GET /openapi.json`。通过 `POST /auth/login` 登录，带 Bearer 令牌处理数据。

| 角色 | 演示口令 | 操作 |
|---|---|---|
| admin | admin-wangxu-demo | 登典礼名册及许可，听校、退回重录、签司仪手卡 |
| operator | operator-wangxu-demo | 录音补交、查看候选及有许可的 WAV |
| viewer | viewer-wangxu-demo | 核对名册、同名提示和签出的台序手卡 |

## 彩排流程

1. 12 月 1 日 08:00 UTC 前录入南厅名册。两位姓林学员登记相同姓名，台位 1、2 分开，排队核验标记分别为 `BADGE-34`、`BADGE-21`。
2. 场务核实通话与录音选择，登记手卡编号 `CONSENT-12A` 及相应 revision。没有同意的队员不能交 PCM。
3. 录音员用 `POST /ceremonies/{code}/roster/{person}/clips` 提交音素 `l in2 q ing1` 和 base64 单声道 16 位 WAV，例如 `TAKE-A.wav`，支持 16/24 kHz 和 120 ms 到 12 s。
4. 待 worker 完成，候选词典 `TPL-LIN-A` 与 `TPL-LIN-B` 两项同分。听校员核对原片 SHA-256 与对应队列标记。拿另一位同学的标记或复制音频均被系统拒绝。
5. 前一片因背景叫号退回并保留原因，补交新录音。听校员使用独立账号核对新片，不采用自审。
6. 第三位选择无声提示后，原录音停用，舞台只接收台位和无声信号。
7. 主管封存司仪的 cue 文件。手卡按台序排列，写入正确音频的 SHA-256 和整体摘要。封存后下发原版本，顺序、姓名及音频不得被改写。

候选模型针对独立维护的同语种音素示例拟合一到三元组 TF-IDF，算归一化余弦相似度并输出三项候选。榜首低于 .24，或前两名差距不超过 .08，需核准台队标记。同名检测基于 Unicode NFKC 与 casefold。同名即使候选领先也需核准标记。音频本体用于人员听校，模型只接收人工提交的音素序列。现行许可下同一片音频在同场只能登记一次。

编排使用 Python 3.11、FastAPI、PostgreSQL、Redis、worker 和 Nginx。业务在 `backend/domain`，约束及外键在 `backend/migrations`，账号和候选词表用 `backend/scripts/seed_demo.py` 幂等安装。角色见 `001_core.sql` 和路由依赖。语种、许可、音频状态与 cue 类型见 `roster.py`、`consent_records.py` 和 `010`、`020`、`040` 业务迁移。可用 `pip install -r backend/requirements.txt` 安装依赖并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`PROJECT_ID`，于 `backend` 本机启动 API `uvicorn main:app` 和 worker `python -m core.queue_worker`。许可证见 [LICENSE](LICENSE)。
