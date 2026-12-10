# -*- coding: utf-8 -*-
"""Write the 2026-12-10 follow-trading review."""
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = r"d:\coding\mom_trading_server\跟单复盘_20261210.docx"


def set_run_font(run, size, bold=False, color=None):
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "微软雅黑"
    if color is not None:
        run.font.color.rgb = color
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")


def shade(cell, hex_color):
    props = cell._tc.get_or_add_tcPr()
    fill = OxmlElement("w:shd")
    fill.set(qn("w:fill"), hex_color)
    fill.set(qn("w:val"), "clear")
    props.append(fill)


def add_para(doc, text, size=11, bold=False, space_after=8, space_before=0):
    para = doc.add_paragraph()
    para.paragraph_format.space_after = Pt(space_after)
    para.paragraph_format.space_before = Pt(space_before)
    para.paragraph_format.line_spacing = 1.15
    run = para.add_run(text)
    set_run_font(run, size, bold)
    return para


def add_heading_text(doc, text, level):
    para = doc.add_heading(text, level=level)
    for run in para.runs:
        set_run_font(run, 16 if level == 1 else 13, True, RGBColor(0x1F, 0x3A, 0x5F))
    return para


def add_bullets(doc, items):
    for text in items:
        para = doc.add_paragraph(style="List Bullet")
        para.paragraph_format.space_after = Pt(4)
        para.paragraph_format.line_spacing = 1.1
        run = para.add_run(text)
        set_run_font(run, 11)


def add_table(doc, headers, rows, widths):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for index, header in enumerate(headers):
        cell = table.rows[0].cells[index]
        cell.text = ""
        para = cell.paragraphs[0]
        run = para.add_run(header)
        set_run_font(run, 9, True, RGBColor(0xFF, 0xFF, 0xFF))
        shade(cell, "1F3A5F")
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            cell = table.rows[row_index + 1].cells[col_index]
            cell.text = ""
            para = cell.paragraphs[0]
            run = para.add_run(value)
            set_run_font(run, 9)
            if row_index % 2 == 1:
                shade(cell, "F4F7FB")
    for row in table.rows:
        for index, width in enumerate(widths):
            row.cells[index].width = Cm(width)
    doc.add_paragraph().paragraph_format.space_after = Pt(6)
    return table


def build():
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal.font.size = Pt(11)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(2)
    run = title.add_run("rx222 跟随 rx000 复盘")
    set_run_font(run, 22, True, RGBColor(0x1F, 0x3A, 0x5F))

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.paragraph_format.space_after = Pt(12)
    run = sub.add_run("2026年12月10日  日盘  上期所")
    set_run_font(run, 12, False, RGBColor(0x5B, 0x6B, 0x7C))

    add_para(
        doc,
        "这份复盘对照了 rx000、rx222 的成交明细和全部报单，以及跟单进程当天的下单记录。盈亏按合约乘数估算，不含手续费。螺纹乘数 10，铜乘数 5，铅乘数 5。",
    )

    add_heading_text(doc, "一、当天约定的跟单规则", 1)
    add_para(doc, "11:17 跟单进程武装之后，规则按出现的先后是下面几条。", space_after=4)
    add_bullets(
        doc,
        [
            "只跟武装之后新出现的报单。启动时已经在簿上的单子不跟，也不用白天、夜盘的钟点去切分。",
            "开仓、改价改量、平仓都要跟。正常跟单比跟踪价被动 3 跳：买减 3 跳，卖加 3 跳。",
            "午后补充：rx222 自己没有跟出来的仓，不跟 rx000 对历史仓的平仓。",
            "15:26 再补充：同一合约、相同手数、方向相反、间隔不超过 3 秒的两笔开仓视为对冲。两腿改挂对手价同时成交；如果大约 1 秒后仍只有一条腿成交，就撤掉另一腿，并把已成交的一腿平掉。",
        ],
    )

    add_heading_text(doc, "二、rx000 当天的单子", 1)
    add_para(
        doc,
        "日盘新开的只有 rb2701 这一对，时间相隔 3 秒，手数都是 1，方向相反，是一手对锁。铜和铅的开仓、以及 cu2612 的平今，都是前一晚夜盘已经成交的旧单。14:57 的强平把这些旧仓和 rb2701 对锁一起平掉。",
    )
    add_table(
        doc,
        ["时间", "合约", "方向", "手数", "成交价", "说明"],
        [
            ["21:00–21:02", "pb2701", "买开", "26", "15425 / 15540", "夜盘旧仓，两笔各 13 手"],
            ["21:01–21:02", "cu2701", "卖开", "4", "93880 / 93890", "夜盘旧仓，两笔各 2 手"],
            ["21:00:33", "cu2612", "卖开", "5", "98830", "夜盘旧仓"],
            ["21:01:12", "cu2612", "买平今", "5", "99220", "夜盘已经把上面 5 手平掉"],
            ["14:22:57", "rb2701", "买开", "1", "3051", "日盘新开，对锁的第一腿"],
            ["14:23:00", "rb2701", "卖开", "1", "3050", "3 秒后的对侧开仓"],
            ["14:57:54", "pb2701", "卖强平", "26", "15565", "平夜盘多单，委托价 14025"],
            ["14:57:54", "cu2701", "买强平", "4", "93923", "平夜盘空单，委托价 102170"],
            ["14:57:54", "rb2701", "卖强平", "1", "3047", "平掉 3051 的多单，委托价 2908"],
            ["14:57:54", "rb2701", "买强平", "1", "3048", "平掉 3050 的空单，委托价 3215"],
        ],
        [3.0, 2.2, 2.0, 1.5, 3.2, 5.5],
    )
    add_para(
        doc,
        "强平的委托价离盘口很远，成交却在市价附近。这种单是用穿透价去保证成交，不能按委托价去理解真实成本。",
        space_before=4,
    )

    add_heading_text(doc, "三、rx222 实际跟到了什么", 1)
    add_para(
        doc,
        "11:17 到 14:22 之间没有新单，启动时簿上的旧单没有被跟，这一段是对的。问题从 14:22 的对锁和随后冒出来的夜盘单开始。",
    )
    add_table(
        doc,
        ["时间", "rx222 动作", "结果", "和规则的关系"],
        [
            ["14:22:58", "rb2701 买开 1 手，3051 减 3 跳 = 3048", "14:33:14 成交", "单腿让价，符合当时规则"],
            ["14:23:00", "rb2701 卖开 1 手，3050 加 3 跳 = 3053", "未成交，14:49 撤销", "对锁的第二腿被让价挂在盘口外"],
            ["14:33:10", "cu2612 卖开 5 手 98830", "未成交，14:57 撤销", "夜盘旧单，内存单号被截短后当成新单"],
            ["14:46", "cu2612 买平今 5 手 99190，连发 3 次", "空仓不足，无法平今", "rx222 没有这手空单，不该跟平仓"],
            ["14:52:09", "cu2701 卖开 2 手，委托 93920", "成交 93930", "夜盘旧空单又被当成新开仓"],
            ["14:55:54", "cu2701 买平今 2 手 93920", "成交", "人工要求有盈利再平，不是跟单"],
            ["14:57:55–59", "pb、cu、rb 的平仓各重试 3 次", "全部拒单：无法平昨", "历史仓和平错方向，外加平今/平昨用错"],
            ["14:59:10", "rb2701、rb2705 各 1 手强平", "成交", "风控强平，不是跟单脚本发出的"],
            ["15:28:02", "又跟一次 rb2701 买开 3048", "非交易时间，拒单", "收盘后，同一张旧单的单号被改写"],
        ],
        [2.6, 5.4, 3.6, 5.8],
    )

    add_heading_text(doc, "四、盈亏和风险", 1)
    add_para(doc, "跟单脚本自己造成的成交只有两段，都不含手续费。", space_after=4)
    add_bullets(
        doc,
        [
            "rb2701：3048 买开 1 手，14:59 被强平在 3047。价差 1 个点，亏损 10 元。这手多单来自对锁只成交了一腿。",
            "cu2701：93930 卖开 2 手，93920 买平今 2 手。价差 10 元/吨，盈利 100 元。这是误跟夜盘旧仓之后，按人工指令在有盈利时平掉的，不是正确跟单带来的利润。",
            "cu2612 卖开 5 手和 rb2701 卖开 3053 都没有成交，随后撤销。",
            "14:57 那十几笔平仓全部被拒，没有成交。其中铜的买平委托价是 102140，铅的卖平委托价是 14040。因为没有对应持仓，交易所拒了。如果当时账上真有仓，这种穿透价会立刻按市价成交。",
        ],
    )
    add_para(
        doc,
        "rb2705 的一对旧对锁（3021 买、3020 卖）不是今天的跟单。14:59 风控强平时，多单平在 2995，空单平在 2996，价差大约亏 20 元。不要把它算进跟单盈亏。",
    )

    add_heading_text(doc, "五、做得不好的地方", 1)
    add_bullets(
        doc,
        [
            "对锁仍按普通单各让 3 跳。买腿 3048 先成交，卖腿挂在 3053，盘口到不了，账户留下裸多。这是今天最实质的策略错误。规则当时就是这样写的，但用在 3 秒内的对侧开仓上不合适。",
            "夜盘已经成交的单，过了几个小时又从内存里冒出来，单号和柜台不一致，基线认不出，就被当成武装之后的新开仓。cu2612 的 5 手和 cu2701 的 2 手都是这么来的。",
            "看到 rx000 平仓就跟，不先看 rx222 有没有这手仓。cu2612、cu2701、pb2701，以及 rb2701 我们没有的那一侧，都被跟了平仓。",
            "上期所的“平仓”被发成平昨。当天开的仓不能用平昨去平，于是连 rb2701 这手真正持有的多单也报出“多仓不足，无法平昨”。同一笔还重试了 3 次，界面上堆出一批相同告警。",
            "强平单的委托价穿过盘口很远，脚本仍按普通限价单去让 3 跳。价格本身通常会按市价成交，真正的问题是跟错了对象、用错了开平。",
            "内存里的报单号不稳定。cu2612 柜台单号 536871103 被读成 53687110；收盘后 rb2701 的 536877755 又被读成 536877752。基线按单号去重，单号一变就失效。",
            "15:00 收盘以后仍会发单。15:28 那笔被拒，只是因为交易所返回了“现在不是交易时间”，脚本自己没有判断时段。",
            "新单主要靠风控端反复点击“所有报单”再读日志，一轮大约 90 到 200 毫秒，查得慢时会再拖一轮。这不是今天亏钱的原因，但解释了为什么做不到更早估计的 50 毫秒。",
        ],
    )

    add_heading_text(doc, "六、已经修掉的问题", 1)
    add_para(doc, "下面这些已经进了正在运行的脚本，15:26 重新武装。启动时簿上的单子再次被当作基线，没有重发。", space_after=4)
    add_bullets(
        doc,
        [
            "解析到一条坏记录不再把整个进程打退出。11:08 曾因此中断，11:17 恢复后这条已经挡住。",
            "跟单进程脱离登录会话运行。本机或 SSH 断开后，服务器上的进程还在。",
            "平仓要先有对应方向的跟单开仓成交。rx222 没有跟出来的铜、铅，以及 rb 没有的那一侧，不再跟着平。",
            "上期所和能源中心跟平仓时改发平今，不再把当天的仓发成平昨。",
            "内存单号如果只是柜台单号少了末尾几位，视为同一张已经见过的单，不再新开。这一条能挡住 cu2612 那种截短，挡不住末位被改写成另一个等长号码。",
            "3 秒内、同合约、同手数、方向相反的两笔开仓改为对冲处理：两腿改挂买一或卖一，不再让 3 跳。大约 1 秒后仍只有一条腿成交，就撤未成交腿，并用平今把已成交腿平掉。",
            "当天已经手工处理的遗留单：撤销 rb2701 卖开 3053，撤销 cu2612 卖开 5 手 98830，cu2701 空头在买回价低于 93930 时平掉，实际成交 93920。",
        ],
    )
    add_para(
        doc,
        "对冲这条是在今天唯一的一对 rb 对锁发生之后才加上的，15:26 之后没有再出现同类新单，所以还没有被一笔真实对锁验证过。",
    )

    add_heading_text(doc, "七、还没有盖住的问题", 1)
    add_bullets(
        doc,
        [
            "报单号在内存里会被改写，而不只是截短。15:28 把已经跟过的 rb2701 买开 536877755 读成 536877752，收盘后的非交易时间又发了一笔 3048 的买开，被交易所拒绝。等长的错号，现有的前缀判断认不出。",
            "跟单开仓名单里仍记着 rb2701 的买。这手多单已经在 14:59 被强平，rx222 账上没有了。名单没有跟着强平更新。如果 rx000 以后再卖平 rb2701，脚本仍可能认为“我们有这手多单”而去跟。",
            "对冲用的“市价”是对手价限价，不是交易所市价单。上期所本来也不接受普通市价。没有新鲜行情时，会退回 rx000 的成交价。那个价格可能仍然挂不上，然后 1 秒后去平已成交腿。这个回退还没在实盘对锁里走过。",
            "对冲只认同一合约。rb2701 对 rb2705 这种跨期，不会被当成一对。",
            "没有交易时段判断。日盘 15:00 之后、夜盘开始之前，只要内存里冒出一张对不上号的旧单，还会再发一次。",
            "打算跟的平仓如果被拒，仍会重试最多 3 次。对象判断一旦再错，告警还会成串出现。",
            "每次重启都要重新放入风控端登录文件，进程读完就删。文件不在，重启会起不来。查询日志写得太满，出问题时不好往回翻。",
        ],
    )

    add_heading_text(doc, "八、结论", 1)
    add_para(
        doc,
        "今天规则内做对的，是 11:17 之后没有去抄启动前的簿，以及 rb2701 第一笔买开按 3 跳跟到 3048 并成交。做得不好的集中在两处：一是 3 秒内的对锁仍各让 3 跳，只成交了买腿；二是内存报单号对不上时，夜盘旧单和旧平仓被当成新单，铜、铅的平仓告警就是这么来的。这些平仓都被交易所拒绝，没有做成仓，但铜、铅的穿透价说明一旦持仓判断再错，损失不会停在告警上。",
    )
    add_para(
        doc,
        "平仓条件和上期所平今已经补上，对冲改挂对手价也已经上线，但还没有一笔实盘对锁可以证明它。收盘后的 15:28 说明单号识别和交易时段仍然是洞。在这两处补上之前，不适合把这次跟单看成已经能稳定复制对锁。",
    )

    footer = doc.add_paragraph()
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer.paragraph_format.space_before = Pt(12)
    run = footer.add_run("材料：rx000、rx222 成交与报单导出，跟单进程 2026-12-10 日志")
    set_run_font(run, 9, False, RGBColor(0x6B, 0x72, 0x80))
    doc.save(OUT)


if __name__ == "__main__":
    build()
    print(OUT)
