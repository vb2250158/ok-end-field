class BattleOutcomeError(RuntimeError):  # 明确战败或错误领奖场景不能由通用异常恢复吞掉。
    pass
