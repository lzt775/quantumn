"""Independent evaluator for RD's registered, backward-looking single-ETF formulas."""
import ast
import json
import operator
import os
from pathlib import Path

import numpy as np
import pandas as pd

OPERATORS = """字段不加 $，只用实际 daily_pv 列。允许数字、+ - * /、括号、
abs(x)、log(x)、lag(x,n)、ret(x,n)、mean(x,n)、std(x,n)、low(x,n)、high(x,n)、
z(x,n,m)、clip(x,limit)。窗口含当前行，除 z 最少 m 行外均需 n 行，标准差 ddof=1。
ret 是 x/lag(x,n)-1，clip 对称截断，保留缺失值。不要用 Python 属性、赋值、未来值或函数嵌套之外的语法。
竞价快照 close、volume、amount、semiclose 已经是昨日值，不要再为昨日 shift(1)。
例如昨日量能冲击为 log(volume/mean(lag(volume,1),20))。代码逐日对账，不允许填补预热缺值。"""
GUIDE = "每个候选 JSON 在 description、formulation、variables 同级增加必填字符串 expression，用以下表达式精确登记公式。"+OPERATORS


def compute(expression, data):
    tree = ast.parse(expression.strip(), mode="eval")
    if len(list(ast.walk(tree))) > 150:
        raise ValueError("表达式过长")
    def window(v):
        if type(v) != int or not 1 <= v <= 2520:
            raise ValueError("窗口必须为正整数")
        return v
    def visit(node):
        if isinstance(node,ast.Name) and "$"+node.id in data:
            return data["$"+node.id].astype(float)
        if isinstance(node,ast.Constant) and type(node.value) in (float,int) and np.isfinite(float(node.value)):
            return node.value
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub):
            return -visit(node.operand)
        ops = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
        if isinstance(node,ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](visit(node.left),visit(node.right))
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords:
            name = node.func.id
            x,*params = [visit(a) for a in node.args]
            if not isinstance(x,pd.Series):
                raise ValueError("函数首项必须是时间序列")
            if not params and name in ("log","abs"):
                return np.log(x) if name=="log" else x.abs()
            if name=="clip" and len(params)==1 and type(params[0]) in (int,float) and params[0]>0:
                return x.clip(-params[0],params[0])
            if name=="z" and len(params)==2:
                w=x.rolling(window(params[0]),min_periods=window(params[1]))
                return (x-w.mean())/w.std()
            if len(params)==1:
                n=window(params[0])
                if name=="lag": return x.shift(n)
                if name=="ret": return x/x.shift(n)-1
                if name in ("mean","std","low","high"):
                    return getattr(x.rolling(n),{"low":"min","high":"max"}.get(name,name))()
        raise ValueError("字段或计算不在本轮表达式目录中")
    with np.errstate(divide="ignore",invalid="ignore"):
        result=visit(tree.body)
    if not isinstance(result,pd.Series):
        raise ValueError("没有生成序列")
    return result.replace([np.inf,-np.inf],np.nan)


def reconcile(values, expressions, data, periods):
    checks=[]
    accepted=[]
    for name in values:
        expr=expressions.get(name)
        row=dict(name=str(name),expression=expr,passed=False)
        checks.append(row)
        try:
            if not isinstance(expr,str) or not expr.strip():
                raise ValueError("未登记可复算的表达式")
            target=compute(expr,data)
            actual=values[name].reindex(target.index).astype(float)
            match=np.isclose(target,actual,atol=1e-5,rtol=1e-4,equal_nan=True)
            bad=target.index[~match]
            row.update(mismatches=len(bad),first=str(bad[0][0])[:10] if len(bad) else None)
            for part in ("train","valid"):
                lo,hi=periods[part]
                x=target.loc[lo:hi]
                row[part]=dict(total=len(x),valid=int(x.notna().sum()))
            if len(bad):
                raise ValueError("代码输出与登记表达式不一致")
            if not row["train"]["valid"] or not row["valid"]["valid"]:
                raise ValueError("训练或验证期无可用值")
            row["passed"]=True
            accepted.append(name)
        except (ValueError,KeyError,SyntaxError,TypeError,ArithmeticError) as exc:
            row["reason"]=str(exc)[:200]
    return values[accepted],checks


def check_experiment(exp,values):
    root=Path(os.environ["RD_ETF_PROTOCOL"]).parent
    data=pd.read_hdf(root/"full/daily_pv.h5",key="data")
    plan=json.loads((root/"etf_protocol.json").read_bytes())
    expressions={t.factor_name:getattr(t,"expression",None) for t in exp.sub_tasks}
    filtered,checks=reconcile(values,expressions,data,plan["periods"])
    exp.checked_columns=list(filtered.columns)
    directory=root/"formula_checks"
    directory.mkdir(exist_ok=True)
    number=Path(os.environ["QUANTUMN_FACTOR_EVENTS"]).name
    tmp=directory/(number+".tmp")
    tmp.write_text(json.dumps(checks,ensure_ascii=False),encoding="utf8")
    tmp.replace(directory/(number+".json"))
    return filtered
