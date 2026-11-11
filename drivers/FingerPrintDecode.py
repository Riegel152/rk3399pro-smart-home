from enum import Enum
from .Misc import *


def checkChk16(cmd):
    """
    Chk16计算
    """
    try:
        chk16 = CHK16(cmd[6:len(cmd) - 2])
        chk16_org = cmd[len(cmd) - 2:]
        return chk16[0] == chk16_org[0] and chk16[1] == chk16_org[1]
    except Exception:
        return False


def isFingerFinded(cmd):
    """
    是否匹配到指纹
    """
    if checkChk16(cmd):
        return cmd[9] == 0
    return False


def getTempleteNum(cmd):
    """
    计算模板总数
    """
    count = 0
    if checkChk16(cmd) and cmd[9] == 0:
        count = cmd[11]
        count += cmd[10] << 8
    return count


def getTempleteArray(cmd, page):
    """
    计算模板列表，返回模板列表索引id
    """
    templeteArray = []
    if checkChk16(cmd) and cmd[9] == 0:
        data_len = cmd[8]
        data_len += cmd[7] << 8
        byte_id = 0
        for byte in cmd[10:data_len + 7]:
            if byte != 0x00:
                for i in range(8):
                    hasTemplete = (byte >> i) & 0x01
                    if hasTemplete != 0:
                        templeteArray.append(page * 256 + byte_id * 8 + i)
            byte_id += 1

    return templeteArray


class SearchCharRst(Enum):
    """
    指纹特征值匹配结果枚举
    """
    found = 0
    error = 1
    empty = 9


def searchMB(cmd):
    """
    指纹特征值匹配结果获取
    返回:
        [识别结果，指纹模板ID，置信度]
    """
    resultArray = []

    if checkChk16(cmd):
        if cmd[9] == SearchCharRst.found.value:
            resultArray.append(SearchCharRst.found.value)
        elif cmd[9] == SearchCharRst.empty.value:
            resultArray.append(SearchCharRst.empty.value)
        else:
            resultArray.append(SearchCharRst.error.value)

        char_id = cmd[11]
        char_id += cmd[10] << 8
        resultArray.append(char_id)

        try:
            score = cmd[13]
            score += cmd[12] << 8
        except Exception:
            score = 0

        resultArray.append(score)

    return resultArray