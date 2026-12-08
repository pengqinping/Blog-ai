#!/usr/bin/env node
// 静态链接校验：构建后跑一遍，提前发现 404（尤其是相对路径层级错误）
// 用法：node check.mjs [输出目录，默认 ./docs]
//
// 检查每个 HTML 里所有相对 href/src 是否能在输出目录里解析到真实文件。
// 这是最容易被忽略、也最常在部署后才暴露的问题：
// 子目录页面里写 <a href="guide/x.html"> 会解析成 /guide/guide/x.html。

import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(process.argv[2] || "docs");
if (!fs.existsSync(ROOT)) {
  console.error(`✗ 目录不存在: ${ROOT}`);
  process.exit(1);
}

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else out.push(p);
  }
  return out;
}

const htmls = walk(ROOT).filter((f) => f.endsWith(".html"));
const broken = [];
let total = 0;

for (const file of htmls) {
  const html = fs.readFileSync(file, "utf8");
  const rel = path.relative(ROOT, file);
  const re = /(?:href|src)="([^"]+)"/g;
  let m;
  while ((m = re.exec(html))) {
    const raw = m[1];
    if (!raw) continue;
    if (/^(https?:|mailto:|data:|javascript:|#|\/\/)/i.test(raw)) continue;
    const clean = raw.split("#")[0].split("?")[0];
    if (!clean) continue;
    total++;
    const target = path.resolve(path.dirname(file), clean);
    if (!fs.existsSync(target) && !fs.existsSync(path.join(target, "index.html"))) {
      broken.push({ page: rel, link: raw, resolved: path.relative(ROOT, target) });
    }
  }
}

console.log(`扫描 ${htmls.length} 个页面，${total} 条相对链接`);
if (!broken.length) {
  console.log("✓ 全部可解析");
} else {
  // 代码块里的示例代码（如 :src="avatarUrl"）会被误判，先按可疑度提示再判断
  console.log(`✗ ${broken.length} 条无法解析，逐条确认：`);
  for (const b of broken) console.log(`  [${b.page}] ${b.link}  →  ${b.resolved}`);
}
process.exit(broken.length ? 2 : 0);
