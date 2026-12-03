import json  # 读取固定源码中的只读页面合同。
import re  # 完整解析等级数字，拒绝截断与歧义。
from datetime import datetime  # 记录官方取得输入帧的观察时间。
from hashlib import sha256  # 把实际输入与原图绑定。
from io import BytesIO  # 编码后先检查预算，再保存文件。
from pathlib import Path  # 将原图限制在官方截图子目录。
from uuid import uuid4  # 每次识别均有唯一标识。

from PIL import Image  # 使用已有依赖保存未经遮挡的原图。

from src.config import config as app_config  # 保留用户截图目录设置。
from src.data.FeatureList import FeatureList as fL  # 复用官方额外奖励模板。
from src.tasks.mixin.common import Common  # 复用当前版本的登录、导航与恢复。


POLICY_PATH = Path(__file__).resolve().parents[3] / 'assets/reward_status_inspection.json'  # 源码内固定策略。
POLICY = json.loads(POLICY_PATH.read_text(encoding='utf-8'))  # 不接受运行请求注入坐标或脚本。


class RewardStatusInspectionTask(Common):  # 独立只读入口，不加入 DailyTask。
    inspection_protocol = 'endfield-reward-status@2'  # 被动观察层据此选择明确合同。

    def __init__(self, *args, **kwargs):  # 初始化官方任务上下文。
        super().__init__(*args, **kwargs)  # 保留原有账号和停止机制。
        self.name = '日常奖励状态检查'  # 与真正领取任务分开显示。
        self.description = '只查看日常、额外奖励提示、通行证任务和所有奖励轨；不领取或购买。'  # 明确行为。
        self.default_config.update({'日常奖励状态': False})  # 新入口必须显式选择范围。

    @staticmethod  # 对同帧 OCR 做纯解析，便于离线验证。
    def numbers_in_region(words, region, image_size):  # 仅接受完全位于指定区域的纯数字。
        width, height = image_size  # 支持官方文本框的真实像素尺寸。
        left, top, right, bottom = region  # 区域基于已查看的 4K 原图。
        values = set()  # 同值重复识别不产生多个等级。
        for word in words:  # 不使用上一次 OCR 的缓存。
            text = ''.join(str(word.name).split())  # 保留完整数字。
            x1, y1 = word.x * 3840 / width, word.y * 2160 / height  # 归一化文本框。
            x2, y2 = (word.x + word.width) * 3840 / width, (word.y + word.height) * 2160 / height  # 右下边界。
            if left <= x1 < x2 <= right and top <= y1 < y2 <= bottom and re.fullmatch(r'[0-9]+', text):  # 不截取前两位。
                values.add(int(text))  # 后续检查合法范围与一致性。
        return values  # 空集合代表未识别，不能推定零级。

    def inspect_page(self, page, category=None):  # 原图与官方识别严格使用同一帧。
        frame = self.next_frame()  # 页面变化后重新取实际官方帧。
        observed_at = datetime.now().astimezone().isoformat()  # 此时间是观察时间，不冒充底层硬件截图时间。
        if frame is None:  # 无帧立即保留失败。
            return None  # 不导出旧缓存图。
        frame = frame.copy()  # 固定 OCR 输入，防止后续取帧替换像素。
        height, width = frame.shape[:2]  # 原始几何必须满足合同。
        if [width, height] != POLICY['imageSize']:  # 不缩放图像伪装为原始 4K。
            return None  # 由正式分辨率准备流程处理。
        words = self.ocr(frame=frame) or []  # 保存本次实际识别输入。
        anchors = {'daily-status': self.lang.daily_routine_mixin.k_8d0e83fc, 'pass-tasks': self.lang.daily_routine_mixin.k_d7613f0e, 'pass-rewards': self.lang.daily_routine_mixin.k_727d1bec}  # 复用当前本地化规则。
        family = 'pass-rewards' if page.startswith('pass-rewards-') else 'pass-tasks' if page.startswith('pass-tasks-') else page  # 稳定页面家族。
        if family in anchors and not self.ocr(frame=frame, match=anchors[family], box=self.box.top):  # 同帧验证页面标题。
            return None  # 错页不进入证据链。
        levels = self.numbers_in_region(words, POLICY['levelRegion'], (width, height)) if family == 'pass-rewards' else set()  # 通行证等级。
        tiers = self.numbers_in_region(words, POLICY['tiersRegion'], (width, height)) if family == 'pass-rewards' else set()  # 完整可见档位。
        identifier = uuid4().hex  # 标识单次官方识别。
        folder = Path(app_config.get('screenshots_folder') or 'screenshots') / 'reward-status'  # 保留用户配置。
        folder.mkdir(parents=True, exist_ok=True)  # 仅创建本任务的截图子目录。
        path = folder / (identifier + '.png')  # 文件名不含账号或 OCR 文本。
        encoded = BytesIO()  # 编码实际原图，不调用遮挡 UID 的展示处理器。
        Image.fromarray(frame[:, :, :3][:, :, ::-1]).save(encoded, format='PNG')  # 无损保存官方 BGR 输入。
        content = encoded.getvalue()  # 哈希对应待保存的完整 PNG。
        count, total = getattr(self, '_inspection_images', 0), getattr(self, '_inspection_bytes', 0)  # 每次调用独立预算。
        if count >= POLICY['maxImages'] or len(content) > 20 * 1024 * 1024 or total + len(content) > POLICY['maxBytes']:  # 与观察层共用上限。
            return None  # 超预算不继续产生磁盘文件。
        path.write_bytes(content)  # 不保留用户账号文本到文件名。
        self._inspection_images, self._inspection_bytes = count + 1, total + len(content)  # 仅记录成功保存的原图。
        result = {'protocol': self.inspection_protocol, 'page': page, 'category': category, 'recognitionId': identifier, 'observedAt': observed_at, 'imagePath': str(path.resolve()), 'imageSize': [width, height], 'inputImageSha256': sha256(content).hexdigest(), 'visibleLevels': sorted(tiers), 'currentLevels': sorted(levels)}  # 只返回观察事实。
        if page == 'daily-status':  # 额外奖励与五档日活跃属于同一官方操作。
            gift = self.find_one(feature=fL.claim_gift, box=self.box.left, threshold=0.8, frame=frame)  # 只匹配模板，不点击奖励。
            result['extraGiftDetected'] = gift is not None  # 未检出仍需独立规则确认，不能直接当已领取。
        return result  # Manager 必须独立识别 UID、领奖标记与所有轨道。

    def inspect_pass_tasks(self):  # 浏览官方领取函数实际遍历的任务类别。
        if not self.wait_click_ocr(match=self.lang.daily_routine_mixin.k_d7613f0e, box=self.box.top, time_out=5):  # 只点击任务标签。
            return False  # 不退回只检查奖励页。
        if self.inspect_page('pass-tasks-overview') is None:  # 保留类别列表的真实原图。
            return False  # 缺图不能宣称覆盖。
        categories = self.wait_ocr(x=0.12, y=0.33, to_x=0.31, to_y=0.80, match=self.lang.daily_routine_mixin.k_105cdd5a, time_out=2, raise_if_not_found=False) or []  # 与官方领取入口一致的类别区域。
        names = [str(box.name) for box in categories]  # 记录所见类别，不添加猜测类别。
        if not 1 <= len(names) <= POLICY['maxTaskCategories'] or len(names) != len(set(names)):  # 歧义或超预算停止。
            return False  # 不用空类别列表代表没有奖励。
        for index, box in enumerate(categories):  # 固定上限内遍历各类别。
            self.click_box(box=box, after_sleep=0.4)  # 仅点击已识别的类别标签。
            if self.inspect_page('pass-tasks-' + str(index), category=names[index]) is None:  # 保存完整任务列表及领取控件状态。
                return False  # 从未点击领取按钮。
        return True  # 仅说明类别观察已完成。

    def inspect_pass_rewards(self):  # 有界遍历所有历史档位，全图保留三条奖励轨及无限奖励区。
        if not self.wait_click_ocr(match=self.lang.daily_routine_mixin.k_727d1bec, box=self.box.top, time_out=5):  # 只点击奖励标签。
            return False  # 禁止误点领取或购买。
        observed, current, previous, reached_first = set(), None, None, False  # 当前调用独立维护覆盖。
        for index in range(POLICY['maxRewardPages']):  # 固定页数与停止边界。
            page = self.inspect_page('pass-rewards-' + str(index))  # 必须以实际保存图中的 OCR 作判断。
            if page is None or len(page['currentLevels']) != 1 or not page['visibleLevels']:  # 等级不明确不能继续。
                return False  # 不从历史页面继承等级。
            level, tiers = page['currentLevels'][0], set(page['visibleLevels'])  # 只消费本帧事实。
            if not 0 <= level <= 60 or any(not 1 <= value <= 60 for value in tiers):  # 完整数值范围校验。
                return False  # 拒绝截断数字或数量误识别。
            if current is not None and current != level or previous == tiers:  # 只读期间等级变化或翻页不动均拒绝。
                return False  # 不用重复图片填充预算。
            current, previous = level, tiers  # 保存等级及上页档位。
            observed.update(tiers)  # 所有经过的档位都来自实际导出帧。
            reached_first = reached_first or 1 in tiers  # 必须实见第 1 档。
            if reached_first and set(range(1, current + 1)) <= observed:  # 中间漏档同样不能成功。
                return True  # 这里只确认查看覆盖，不判定奖励是否已领取。
            if index + 1 < POLICY['maxRewardPages']:  # 最后一页失败后不额外发送输入。
                coordinates = POLICY['forwardSwipe' if reached_first else 'backwardSwipe']  # 先回首档，再补未观察的高档。
                self.swipe_relative(*coordinates, duration=0.6, settle_time=0.4)  # 坐标由历史原图估计，需新实机验证移动与覆盖。
        return False  # 达到上限仍缺档，保持检查失败。

    def run(self):  # 只读检查整个 claim-daily-reward 的相关页面。
        if self.config.get('日常奖励状态') is not True:  # 必须正式选择唯一支持的操作。
            raise ValueError('select claim-daily-reward read-only inspection')  # 不隐式扩大范围。
        self._inspection_images, self._inspection_bytes = 0, 0  # 新调用不复用旧观察预算。
        self.ensure_main(time_out=420)  # 保留 ef126fresh1 的刷新帧与登录修复。
        if self.inspect_page('account-before') is None:  # 保存带原始 UID 的主界面输入。
            return False  # 身份图缺失时不继续。
        self.press_key('f8')  # 复用官方行动手册入口。
        if not self.wait_click_ocr(match=self.lang.daily_routine_mixin.k_8d0e83fc, box=self.box.top, time_out=5):  # 仅切换日常页。
            return False  # 保留失败现场。
        if self.inspect_page('daily-status') is None:  # 五档与额外奖励提示保留在同帧。
            return False  # 不把日常页存在等同已领取。
        if not self.wait_click_ocr(match=self.lang.daily_routine_mixin.k_23926d61, box=self.box.bottom_right, time_out=5):  # 复用前往通行证入口。
            return False  # 不点击领取控件寻路。
        if not self.inspect_pass_tasks() or not self.inspect_pass_rewards():  # 必须包含任务类别与完整档位历史。
            return False  # 禁止 daily-only 部分结果冒充完整检查。
        self.ensure_main(time_out=60)  # 由官方恢复能力返回主界面，不触发武器补给或购买。
        if self.inspect_page('account-after') is None:  # 后置身份原图与前置图同属本次调用。
            return False  # 缺少闭合身份证据时不宣称完成。
        return True  # 官方观察完成；完整领奖判定仍归 Manager 的独立规则。
