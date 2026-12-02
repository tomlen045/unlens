# Changelog

## 1.0.0 (2026-12-02)

- 六类判决：UR-01 偏好 / UR-02 容器与应用支持 / UR-03 缓存 / UR-04 启动项 /
  UR-05 孤儿 helper / UR-06 孤儿启动项（--all 全盘模式）
- 基线漂移：UR-90 新增 / UR-91 已消失 / UR-92 体积变化（--baseline save|check）
- UR-04 三重匹配：plist 文件名 / Label / 程序路径
- UR-06 相对路径兜底：plist 同目录解析，不以 / 开头的路径按字面判
- --min-age 只报账面年龄达标的老残留；--deep 读已装 App 的 Info.plist 提取 Bundle ID
- --json 机器可读输出；退出码 0/1/2 可接 cron
- 不变量：只读（唯一写入=基线文件）/ 零依赖 / 零联网 / 不读文件内容
- selftest 26 项全绿（合成 HOME、正反例双向、只读全树指纹）
