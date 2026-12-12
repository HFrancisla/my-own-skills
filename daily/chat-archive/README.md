# Chat Archive

显式调用的对话整理归档 Skill：按对话场景加载对应参考方向，去噪重组为高密度 Markdown 文档；涵盖多模块时按编号单层平铺拆分。

## 目录结构

```plaintext
chat-archive/
├── SKILL.md                    # 入口：场景路由、切分形态、重组图示与交付标准
├── README.md                   # 使用说明
├── agents/
│   └── openai.yaml             # Agent 元数据配置
└── references/
    ├── knowledge.md            # 知识学习：一题一文、源码带读、实验结论与边界对比
    ├── research.md             # 资料调研：结论先行、资料梳理/方案选型、边界时效与信源
    └── troubleshooting.md      # 问题排查：问题现场、根因与抓手、闭环解法与避坑复盘
```

## 使用示例

- 「用 chat-archive 将上述对话中的核心知识整理归档至 `/path/to/docs`。」
- 「用 chat-archive 把刚才排查报错的过程整理成一份排错复盘文档。」
- 「用 chat-archive 把上面调研的几个方案整理归档，重点保留对比和取舍依据。」

执行入口见 [SKILL.md](SKILL.md)，各场景侧重方向与约束见 `references/`。
