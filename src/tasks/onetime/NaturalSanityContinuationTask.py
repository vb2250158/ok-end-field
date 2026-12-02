"""Current world observation or one authorized official natural-sanity battle."""
from datetime import datetime,timezone
from hashlib import sha256
import re
from src.tasks.onetime.DailyBattleTask import DailyBattleTask
from src.tasks.onetime.DailyRewardTask import DailyRewardTask
from src.tasks.onetime.RewardStatusInspectionTask import RewardStatusInspectionTask
from src.core.natural_continuation_transport import NaturalContinuationTransport,require
from src.core.battle_outcome import BattleOutcomeError
from src.data.FeatureList import FeatureList as fL
from src.data.world_map import STAGE_CATEGORY_ENERGY_POOLING
from src.data.world_map_utils import get_stage_category


class NaturalSanityContinuationTask(DailyBattleTask):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.name='当前自然理智有限续行'
        self.description='只读当前余额，或执行 Manager 已冻结的一场自然理智计划。'
        self.transport=None;self._claim_active=False;self._claim_calls=set();self._battle_active=False
        self._readonly_returning=False;self._readonly_return_keys=0;self._readonly_next_return_at=0

    def _guard(self):
        require(self.transport is not None,'transport_required');self.transport.guard()

    def press_key(self,key,*args,**kwargs):
        self._guard();self.transport.input_count+=1
        return super().press_key(key,*args,**kwargs)

    def send_key(self,key,*args,**kwargs):
        self._guard();self.transport.input_count+=1
        return super().send_key(key,*args,**kwargs)

    def swipe(self,*args,**kwargs):
        self._guard();self.transport.input_count+=1
        return super().swipe(*args,**kwargs)

    def send_key_down(self,key,*args,**kwargs):
        self._guard();self.transport.input_count+=1
        return super().send_key_down(key,*args,**kwargs)

    def click(self,*args,**kwargs):
        self._guard();self.transport.input_count+=1
        return super().click(*args,**kwargs)

    def active_and_send_mouse_delta(self,*args,**kwargs):
        self._guard();self.transport.input_count+=1
        return super().active_and_send_mouse_delta(*args,**kwargs)

    def is_main(self,esc=False):
        # No generic login/monthly/check-in claim recovery in this scoped task.
        self._guard()
        if not self._readonly_returning:
            return RewardStatusInspectionTask.is_main(self,esc=esc)
        frame=self.next_frame();require(frame is not None,'return_frame')
        unsafe=(fL.one_click_claim,fL.check_in_close,fL.monthly_card,fL.monthly_card2,
                fL.logout,fL.login_reward_icon,fL.skip_dialog_confirm,
                fL.left_battle,fL.log_out_confirm,fL.reward_ok)
        require(not any(self.find_one(feature=feature,frame=frame) for feature in unsafe),
                'readonly_return_popup')
        if self.in_world():return True
        anchors=(self.lang.daily_battle_mixin.k_79f91106,self.lang.battle_outcome.protocol_entry,
                 self.lang.daily_routine_mixin.k_8d0e83fc,self.lang.daily_routine_mixin.k_d7613f0e,
                 self.lang.daily_routine_mixin.k_727d1bec)
        require(any(self.ocr(frame=frame,match=a) for a in anchors),'readonly_return_unknown_page')
        require(self._readonly_return_keys<3,'readonly_return_limit')
        if esc:
            self.press_key('esc');self._readonly_return_keys+=1
        return False

    def _consume_stamina_potions(self):
        raise BattleOutcomeError('endfield_natural_refill_forbidden')

    def _current(self):
        self.ensure_main(time_out=15)
        self.transport.snapshot('account-before')
        self._reset_battle_state();self._resolve_stage_from_sequence()
        self.battle_ctx.category_name=get_stage_category(self.battle_ctx.stage_name)
        require(self.battle_ctx.stage_name==self.transport.scope['stage']
                and self.battle_ctx.category_name!=STAGE_CATEGORY_ENERGY_POOLING
                and self._battle_stage_cost==self.transport.scope['officialCost'],'official_stage_changed')
        self.battle_ctx.extra_run_limit=0;self.battle_ctx.no_battle=False
        self._open_index()
        self.transport.snapshot('index-before')
        require(self.to_stage() is True,'stage_detail_unavailable')
        _,meta=self.transport.snapshot('stage-before')
        return meta

    def _return_world(self):
        self._readonly_returning=True;self._readonly_return_keys=0
        try:self.ensure_main(time_out=15)
        finally:self._readonly_returning=False

    def _claim_page(self):
        self._check_reward_scene()
        deadline=self.active_time()+15
        while not self.find_one(feature=fL.get_claim_page):
            self._check_reward_scene()
            require(self.active_time()<deadline,'claim_page_timeout')
            require(bool(self.ocr(match=self.lang.battle_outcome.claim_interaction,box=self.box.bottom_right)),
                    'claim_interaction_missing')
            self.press_key('f',down_time=.2);self.sleep(.2)

    def _fresh_claim(self):
        permit=self.transport.claim_permit
        require(permit is not None and permit.get('maximumClaims')==1,'claim_permit_required')
        frame,provenance=self.transport.native_frame();rule=permit['rule']
        require(list(frame.shape[:2][::-1])==rule['imageSize'] and self.find_one(feature=fL.get_claim_page,frame=frame),
                'claim_page_changed')
        words=self.ocr(frame=frame) or []
        # The second official confirm must still be the same natural-sanity
        # reward page. A resource recovery/purchase modal is never confirmed.
        denied=('购买','补充理智','恢复理智','应急理智','理智加强剂','源石','源晶','充值')
        require(not any(term in str(word.name) for word in words for term in denied),
                'claim_resource_recovery_forbidden')
        def texts(name):
            a,b,c,d=rule['regions'][name]
            return {''.join(str(w.name).split()) for w in words if a<=w.x<w.x+w.width<=c and b<=w.y<w.y+w.height<=d}
        def one(name,pattern):
            values={re.fullmatch(pattern,t).group(1) for t in texts(name) if re.fullmatch(pattern,t)}
            require(len(values)==1,'claim_'+name+'_ambiguous');return values.pop()
        require(sha256(one('uid',r'UID[:：]?(\d{6,20})').encode()).hexdigest()==permit['uidSha256']
                and self.transport.scope['stage'] in texts('stage')
                and bool(texts('unclaimed')&{'领取奖励','获得奖励','可领取'})
                and int(one('sanity',r'(\d{1,4})/\d{1,4}'))==permit['sanityBeforeActual']
                and int(one('price',r'(\d{1,3})'))==self._battle_stage_cost,'claim_facts_changed')
        require((datetime.now(timezone.utc)-datetime.fromisoformat(provenance['capturedAt'])).total_seconds()<=5,
                'claim_capture_stale')

    def wait_click_feature(self,feature,*args,**kwargs):
        if self._claim_active and feature in {fL.battle_cost_x1,fL.skip_dialog_confirm}:
            require(feature not in self._claim_calls,'claim_control_repeated')
            self._guard()
            require(datetime.now(timezone.utc)<datetime.fromisoformat(self.transport.claim_permit['expiresAt']),
                    'claim_permit_expired')
            if feature==fL.battle_cost_x1:self._fresh_claim()
            else:
                require(fL.battle_cost_x1 in self._claim_calls,'claim_control_order')
                self._fresh_claim()
            self._claim_calls.add(feature)
        return super().wait_click_feature(feature,*args,**kwargs)

    def get_claim(self):
        require(self._battle_active and not self._claim_calls,'one_battle_claim_only')
        self._claim_page();_,before=self.transport.snapshot('claim-before')
        self.transport.claim_permit=self.transport.permission('claim',before)
        self._claim_active=True
        try:result=super().get_claim()
        finally:self._claim_active=False
        require(self._reward_confirm_control_completed is True,'official_claim_control_failed')
        self.sleep(.4)
        _,reward=self.transport.snapshot('reward-after')
        self.transport.permission('reward-seen',reward)
        # The independent Manager rule has confirmed a reward page. Close only
        # this official reward acknowledgement before the normal leave flow.
        if self.find_one(feature=fL.reward_ok,box=self.box.bottom,threshold=.8):
            require(self.wait_pop_up(time_out=3),'reward_acknowledgement_failed')
        return result

    # Delegate the complete inspection unchanged. Dynamic calls retain the
    # installed passive observer; raw PNGs and its index remain authoritative.
    inspection_protocol=RewardStatusInspectionTask.inspection_protocol
    numbers_in_region=staticmethod(RewardStatusInspectionTask.numbers_in_region)

    def inspect_page(self,*args,**kwargs):
        self._guard()
        return RewardStatusInspectionTask.inspect_page(self,*args,**kwargs)

    def inspect_pass_tasks(self):
        return RewardStatusInspectionTask.inspect_pass_tasks(self)

    def inspect_pass_rewards(self):
        return RewardStatusInspectionTask.inspect_pass_rewards(self)

    def _daily_inspect(self):
        self.config['日常奖励状态']=True
        require(RewardStatusInspectionTask.run(self) is True,'daily_inspection_incomplete')

    def run(self):
        self.transport=NaturalContinuationTransport(self);self.transport.attach()
        scope=self.transport.scope;phase=scope['phase']
        saved_config=self.config
        self.config=dict(saved_config)
        self.config[self.CFG_USE_LIMITED_STAMINA_POTION]=False
        self.config[self.CFG_STAMINA_CONTINUE_COUNT]=0
        self.config['本次最多领取次数']=1
        self.config['体力本']=scope['stage'];self.config['刷本序列']=[]
        self.config[self.CFG_STAGE_REWARD_TIER]=self.REWARD_TIER_KEEP
        self.config[self.CFG_PRE_ENTER_TEAM_SWITCH]=self.PRE_ENTER_TEAM_SWITCH_NONE
        self.transport.emit('started','official current natural-sanity phase entered')
        try:
            if phase in {'observe','battle_once'}:
                stage=self._current()
                if phase=='observe':
                    self._return_world()
                    self.transport.emit('natural_done',{'phase':phase,'businessCompletion':False})
                    return True
                permit=self.transport.permission('battle',stage)
                require(permit['maximumClaims']==1 and permit['naturalSanityActual']>=self._battle_stage_cost,
                        'battle_permission')
                self.battle_ctx.left_ticket=permit['naturalSanityActual']
                self._battle_active=True
                require(self.battle_space() is True,'official_battle_failed')
                self._battle_active=False
                self._return_world();self.transport.snapshot('account-after')
                self._open_index();_,after=self.transport.snapshot('index-after')
                accepted=self.transport.permission('settled',after)['businessCompletion']
                self._return_world()
                self.transport.emit('natural_done',{'phase':phase,'businessCompletion':accepted})
                return True
            if phase in {'observe_daily','claim_daily'}:
                self._daily_inspect()
                _,before=self.transport.snapshot('daily-before')
                accepted=False
                if phase=='claim_daily':
                    self.transport.permission('daily',before)
                    require(DailyRewardTask.claim_daily_rewards(self) is True,'official_daily_claim_failed')
                    self._daily_inspect()
                    _,after=self.transport.snapshot('daily-after')
                    accepted=self.transport.permission('daily-settled',after)['businessCompletion']
                self.transport.emit('natural_done',{'phase':phase,'businessCompletion':accepted})
                return True
            raise BattleOutcomeError('endfield_natural_phase_invalid')
        except Exception:
            self.transport.emit('human_required',{'code':'endfield_natural_phase_unresolved',
                'message':'当前续行未完成，停止队列并保留现场。'})
            raise
        finally:
            self.config=saved_config
            self.release_yolo_detector()
