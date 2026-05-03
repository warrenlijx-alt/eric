# 分级阅读推荐 Demo

这个版本只实现第一段流程：

1. 用户进入阅读页
2. 用户完成 LLM 动态单词测试并自动生成建议等级
3. 用户确认或手动调整等级
4. 系统根据用户当前等级推荐文章
5. 用户选择感兴趣的主题开始阅读

页面采用全屏分步体验：

1. 起始页
2. 单词测试页
3. 等级确认页
4. 主题选择页
5. 推荐文章页
6. 阅读正文页
7. 学习主页

学习主页包含：

- 阅读历史
- 生词本
- AI词汇分析
- 词汇练习
- 开始阅读

## 技术方案

- 前端：原生 HTML / CSS / JavaScript
- 后端：Python 标准库 HTTP 服务
- 数据库：SQLite
- 推荐逻辑：本地精选文章 + 等级优先匹配 + 主题排序
- 单词测试：Clawkey/OpenAI-compatible LLM 动态出题；测试量尺从 `L1 · 美国小学4年级阅读` 到 `L12 · 美国大学成熟阅读`，LLM 会为每题返回难度分数和难度分析；未配置 key 时使用本地题库自适应兜底

## Clawkey 配置

项目根目录已经有 `.env`：

```text
CLAWKEY_API_KEY=
CLAWKEY_BASE_URL=https://api.clawkey.vip/v1
CLAWKEY_MODEL=gpt-5.5
CLAWKEY_API=responses
CLAWKEY_TIMEOUT=12
```

把 `CLAWKEY_API_KEY` 填好后重启服务即可。动态测试会从 `L1 · 美国小学4年级阅读` 开始，答对后提升下一题难度，最高挑战到 `L12 · 美国大学成熟阅读`；最终能力结果会映射到 A1-C2 阅读推荐等级。

SQLite 数据库默认保存到：

```text
app/data/learning.sqlite3
```

## 启动方式

```bash
cd /Users/lijiajun/Desktop/1/单词
python3 -m app.server
```

启动后访问：

[http://127.0.0.1:8000](http://127.0.0.1:8000)

## 测试

```bash
cd /Users/lijiajun/Desktop/1/单词
python3 -m unittest discover -s tests
```

## 后续可扩展

- 动态生成或改写分级文章
- 自动做文章难度分级
- 根据用户词汇掌握情况做更细的推荐
