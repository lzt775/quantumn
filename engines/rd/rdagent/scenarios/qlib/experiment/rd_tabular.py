"""Selectable factor estimators for Qlib DatasetH, including purged walk-forward refits."""
import numpy as np
import pandas as pd
from pathlib import Path
from qlib.model.base import Model
from qlib.data.dataset.handler import DataHandlerLP
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import ElasticNet, LinearRegression, LogisticRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


class FactorEstimator(Model):
    def __init__(self, method, validation="holdout", refit_days=20, window_days=120, horizon=1, tuning=None, compare=None,study=False):
        self.method = method
        self.validation = validation
        self.refit_days = refit_days
        self.window_days = window_days
        self.horizon = horizon
        self.tuning = tuning or {}
        self.compare = compare
        self.study = study

    @staticmethod
    def _features(frame):
        return frame.replace([np.inf, -np.inf], np.nan).fillna(0).to_numpy(dtype=float)

    def _fit(self, rows):
        if getattr(self,"required",None):
            rows=rows.loc[np.isfinite(rows["feature"][self.required]).all(axis=1)]
        rows = rows.loc[np.isfinite(rows["label"].iloc[:, 0])]
        if rows.empty:
            raise ValueError("The training window contains no available return labels")
        f=rows["feature"]
        x, y = self._features(f[getattr(self,"columns",f.columns)]), rows["label"].iloc[:, 0].to_numpy()
        if self.method == "group":
            # Choose one feature on training data only, then estimate returns in five training quantiles.
            xy = pd.DataFrame(x)
            corr = xy.corrwith(pd.Series(y), method="spearman").abs().fillna(0)
            self.col = int(corr.idxmax())
            groups = min(len(y), self.tuning.get("groups", 5))
            self.edges = np.unique(np.quantile(x[:, self.col], np.arange(1, groups) / groups))
            bins = np.searchsorted(self.edges, x[:, self.col])
            self.means = [y[bins == i].mean() if (bins == i).any() else y.mean() for i in range(len(self.edges)+1)]
            return
        if self.method == "logistic":
            up = y > 0
            self.class_means = None
            if up.all() or not up.any():
                self.model = DummyRegressor().fit(x, y)
                return
            self.class_means = [y[~up].mean(), y[up].mean()]
            self.model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500, **self.tuning)).fit(x, up)
            return
        if self.method == "lightgbm":
            from lightgbm import LGBMRegressor
            model = LGBMRegressor(n_estimators=100, num_leaves=15, n_jobs=2, random_state=42, verbosity=-1)
        else:
            models = {"linear": LinearRegression(), "ridge": Ridge(alpha=1),
                      "elastic": ElasticNet(alpha=0.0001, max_iter=3000),
                      "forest": RandomForestRegressor(n_estimators=80, min_samples_leaf=5, random_state=42, n_jobs=2)}
            model = models[self.method]
        model.set_params(**self.tuning)
        self.model = make_pipeline(StandardScaler(), model).fit(x, y)

    def _score(self, frame):
        frame=frame[getattr(self,"columns",frame.columns)]
        x = self._features(frame)
        if self.method == "group":
            values = np.take(self.means, np.searchsorted(self.edges, x[:, self.col]))
        elif self.method == "logistic" and self.class_means is not None:
            values = self.model.predict_proba(x) @ self.class_means
        else:
            values = self.model.predict(x)
        result=pd.Series(values, index=frame.index)
        if getattr(self,"required",None):
            result=result.where(np.isfinite(frame[self.required]).all(axis=1),0.)
        return result

    def fit(self, dataset, **kwargs):
        train = dataset.prepare("train", col_set=["feature", "label"], data_key=DataHandlerLP.DK_L)
        if not self.compare:
            self._fit(train)
            return
        valid = dataset.prepare("valid", col_set=["feature", "label"], data_key=DataHandlerLP.DK_I)
        if train.index.get_level_values("datetime").max() >= valid.index.get_level_values("datetime").min():
            raise ValueError("训练与验证日期重叠")
        label = valid["label"].iloc[:, 0]
        if not np.isfinite(label).all():
            raise ValueError("验证期缺少收益标签，无法在同一批样本上比较")
        scores = pd.DataFrame({"actual": label})
        if self.study:
            from rd_study import design
            path=Path("combined_factors_df.parquet")
            new=list(pd.read_parquet(path)["feature"].columns) if path.exists() else []
            design(self,train,new)
            forecast=self._members(dataset,"valid",valid["feature"])
            pd.concat([scores,forecast],axis=1).to_parquet("validation_predictions.parquet")
            return
        candidates = {}
        for name in self.compare:
            model = FactorEstimator(name, validation=self.validation, refit_days=self.refit_days,
                                    window_days=self.window_days, horizon=self.horizon,
                                    tuning=self.tuning if name == self.method else {})
            if self.validation == "holdout":
                model._fit(train)
                scores[name] = model._score(valid["feature"])
            else:
                scores[name] = model._walk(pd.concat([train,valid]),valid["feature"])
            if not np.isfinite(scores[name]).all():
                raise ValueError(f"{name} 预测缺失")
            candidates[name] = model
        errors = scores[self.compare].sub(label, axis=0).pow(2).mean()
        winner = errors.idxmin()
        self.__dict__.update(candidates[winner].__dict__)
        scores.to_parquet("validation_predictions.parquet")

    def predict(self, dataset, segment="test"):
        features = dataset.prepare(segment, col_set="feature", data_key=DataHandlerLP.DK_I)
        if getattr(self,"members",None):
            return self._members(dataset,segment,features)[self.winner]
        if self.validation == "holdout" or segment != "test":
            return self._score(features)
        # Filter by session before each fit. The last label requires the open H+1 days later.
        rows = pd.concat(dataset.prepare(["train", "valid", "test"], col_set=["feature", "label"], data_key=DataHandlerLP.DK_L))
        return self._walk(rows,features)

    def _members(self,dataset,segment,features):
        from rd_study import blend
        if self.validation=="holdout":
            preds={name:m._score(features) for name,m in self.members.items()}
        else:
            parts=["train","valid"] if segment=="valid" else ["train","valid",segment]
            rows=pd.concat(dataset.prepare(parts,col_set=["feature","label"],data_key=DataHandlerLP.DK_L))
            preds={name:m._walk(rows,features) for name,m in self.members.items()}
        return blend(self,pd.DataFrame(preds),features)

    def _walk(self, rows, features):
        # During development the scoring segment is an alias for validation.
        rows = rows.loc[~rows.index.duplicated(keep="first")]
        dates = rows.index.get_level_values("datetime")
        days = dates.unique().sort_values()
        predict_dates = features.index.get_level_values("datetime")
        test_days = predict_dates.unique().sort_values()
        predictions = []
        for offset in range(0, len(test_days), self.refit_days):
            block = test_days[offset:offset+self.refit_days]
            known = days[days < block[0]][:-(self.horizon + 1)]
            if self.validation == "rolling":
                known = known[-self.window_days:]
            self._fit(rows.loc[dates.isin(known)])
            predictions.append(self._score(features.loc[predict_dates.isin(block)]))
        return pd.concat(predictions).reindex(features.index)
