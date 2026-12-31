# TalkFrame ｜ 数字人口播工作台

给 WorkBuddy 或支持 SKILL.md 的助手。交付到待审，不连接发布账号。无人物素材、API 密钥、模型权重或预付额度。先看 [拍摄与提示词](references/shoot.md)、[口播样例](references/copy.md)、[对照验片](references/review.md)。

## 转发后怎么用

把 ZIP 解压，将完整的 talkframe 文件夹交给 WorkBuddy。可以直接对它说：

> 请读取这个目录里的 SKILL.md，把整个目录作为个人技能 talkframe 安装。若有同名技能先比较版本，不要覆盖。先试运行“给企业老板讲一件带新人的小事，30 秒，给我三条口播，只看文案，不调付费接口”。

手动安装时，可把整个文件夹放在 ~/.workbuddy/skills/talkframe/，检查下一层直接就是 SKILL.md。重新打开会话，明确指定使用 talkframe。也可以免安装，直接让助手读取 SKILL.md。密钥只在自己的电脑上配置，勿粘贴进聊天或仓库。

## 离线试跑

在含 SKILL.md 的目录下运行。基础命令只要 Python 3.10+。demo 和 finish 还需系统 ffprobe、支持 libass 和 libx264 的 FFmpeg、中文字体。可用 TF_FFMPEG 指定可执行文件，TF_FONT 指定已安装的字体名。如系统 FFmpeg 缺少 libass，可在自己的虚拟环境安装可选依赖 `python3 -m pip install '.[media]'`。依赖安装可能联网。Windows 可将 python3 换成 py。

```sh
python3 -m talkframe plan jobs/first examples/lesson.json
python3 -m talkframe demo jobs/first
```

打开 jobs/first/demo/video.mp4。demo 是本地无声文字排版测试，不生成人脸。正式任务建议在技能目录之外建立独立工作区。复制示例 JSON，修改 title、seconds（4–30 整秒）、scene（warm、books、studio）、lines（每行不超过 11 字）与 keywords。选填 starts 为每行起始秒数，严格递增。未提供时按字数预估，务必听校。改稿后重新 plan 到新目录，不手改已建任务。

## 可选步骤

下面的命令彼此独立。按需求选择，示例路径请换成本人已授权的文件。

**通过 Agy 起稿**　事先登录，使用 agy models 中当前账号可用的 Gemini 名称。会将选题发给服务，占用其额度。不要放人名、机构内部资料或密钥。失败时检查登录和额度，不自动换模型。

```sh
agy models
python3 -m talkframe draft '职校学生用 AI 做报价单，老师怎么考' --model gemini-4-hydrogen-low --output jobs/draft.txt
```

**声音**　默认用现成的定稿 PCM WAV，可跳过火山。若需参考配音，手动配置 ARK_API_KEY，核对当时价格并确认费用后再执行以下命令。参考干声 2–30 秒。按服务商实际计费，无硬限额，不能购买永久音色。只试听，不会接着自动下视频单。

```sh
python3 -m talkframe voice jobs/first --ref inputs/reference.wav --authorized --approve-voice
```

若只下载失败且有 voice-private.json，可用 fetch-voice jobs/first 取回。该文件可能含临时地址，不要外发。试听 voice.wav 后再决定是否做视频。视频用的配音长度需介于目标时长减 2 秒和目标时长之间。

**灵鹿照片生成**　quote 查公开价；设置 LINGLU_API_KEY 后还查权限和余额。提交会上传人物图、空景图、定稿音频和提示词，服务为 Seedance 2.6 Flash 特价档、720p、9:16。每张 JPG/PNG 和音频各小于 30 MB。先看 plan.json 和 prompt.txt，后者仅供阅读，实际提示从计划构造。

```sh
python3 -m talkframe quote jobs/first
# 以下仅在确认本次上传、计费且已设置 APPROVED_POINTS 后执行
python3 -m talkframe submit jobs/first --portrait inputs/person.jpg --scene inputs/room.jpg --audio inputs/approved.wav --authorized --approve-video --max-points "$APPROVED_POINTS"
python3 -m talkframe status jobs/first
```

按每元 100 积分换算，向上取整。max-points 只控制提交前的报价，平台实际扣款以账单为准。无明确价格或超额则中止。voice.lock 和 submit.lock 只保护同一任务目录，重新建目录无法防重复。遇超时或失败，查原记录，禁止自动补单。status 只查一次，成功时取回 source.mp4。测试覆盖本地流程及模拟请求，付费端点需按当前平台实测。

**本机替代路径**　有现成的 Apple Silicon MuseTalk 1.5 MLX 环境时，可使用连续单人视频底片，画面会居中裁成竖屏。先看脸是否处于中央。运行目录需要 python3、python/ 模块目录（含 musetalk_mlx、MLX、NumPy、OpenCV、SciPy）、兼容的 weights/ 和 track。可用 `swiftc -O scripts/track.swift -o /path/to/runtime/track` 编译追踪器。底片须比语音长，本机需 FFmpeg。环境与权重请自行核实许可和兼容性，技能不自动安装。仅使用本人信任的运行目录。

```sh
python3 -m talkframe local jobs/first --runtime /path/to/runtime --video inputs/person.mp4 --audio inputs/approved.wav --authorized
```

**本地精修与质检**　默认读取任务中的 source.mp4，也可加 --source 指向已有的含音轨数字人视频。输出目录必须尚不存在。

```sh
python3 -m talkframe finish jobs/first
```

review/ 内有 video.mp4、captions.ass、cover.jpg、check.jpg、report.json。1080×1920，30 fps，H.264 High，CRF 18，AAC 48 kHz 目标 192k，单遍响度处理以 −14 LUFS 为目标。保留比例补边，不恢复原本缺失的细节。每 3 秒及片长内的第 10、13、17 秒取样。脚本校验解码、规格和音画时长；人脸相似、实际响度、口型与字幕位置需要另验。

开发自测可安装 `.[test]`，运行 `python3 -m pytest -q`。只分享经核对的代码与模板，不分享整个工作目录。
