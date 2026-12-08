// 站点配置：改这里就能改整站外观与结构
export default {
  site: {
    title: "Agent 应用开发教程",
    subtitle: "12 个知识点，从入门到高级",
    description: "系统化的 Agent 应用开发教程：LLM 调用、Prompt 工程、工具调用、Agent 循环、记忆、RAG、规划、多 Agent、评测、安全与生产工程。",
    logo: "AG",
    footer: "Agent 应用开发教程系列 · 从入门到高级",
    lang: "zh-CN",
  },

  // 构建输出目录。GitHub Pages 从 main 分支 /docs 发布最省事
  outDir: "docs",

  // 基础资源目录（主题样式、高亮库、favicon）
  assetsDir: "blog/assets",

  // demo 目录：整目录复制到 <outDir>/demos
  demosDir: "demos",

  // 图片路径重写：md 里写 ../images/x.png，构建后指向 assets/images/x.png
  // 配合 copyDirs 一起用
  imageRewrite: [{ from: "../images/", to: "assets/images/" }],
  copyDirs: [{ from: "images", to: "assets/images" }],

  // 系列（collection）：每个系列一个目录、一个列表页
  // 文章元数据全部来自 md 的 frontmatter，新增文章不需要改这里
  collections: [
    {
      id: "posts",              // 同时是 URL 路径：/posts/xxx.html
      title: "Agent 应用开发",
      subtitle: "按知识点拆分的系列教程，每篇独立深入",
      intro: "从 LLM 基础调用到生产级多 Agent 系统，12 个知识点逐层递进。每篇含原理、可运行代码、常见坑与自查清单；04、05 篇附完整可运行示例项目。",
      dir: "content/posts",
      badge: { type: "level" }, // 用 frontmatter.level 做彩色徽章
      tocLevels: [2, 3],        // 目录抓取哪几级标题
      cardLabel: "阅读 →",
      cardLabelDemo: "阅读 + 交互 Demo →",
    },
  ],
};
