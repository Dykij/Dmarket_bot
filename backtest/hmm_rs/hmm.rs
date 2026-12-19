//! HMMRegimeDetector.calibrate (src/analysis/algo_pack/hmm_regime.py) for the backtest only.
//!
//! The operation order is the one of the Python code, so the result is bit-identical:
//! - Python 3.12+ `sum()` of floats is compensated (Neumaier), see `Sum`;
//! - `x ** 2` is the C library pow(), so the exponent is hidden from the optimizer.
//! When the Python code changes, change this file too: the check in hmm_native.py stops the run
//! if the results differ.
//!
//! Build: see backtest/hmm_native.py.

use std::hint::black_box;

const K: usize = 4;
type Row = [f64; K];

/// Python's float `sum()`.
struct Sum {
    hi: f64,
    lo: f64,
}

impl Sum {
    #[inline(always)]
    fn add(&mut self, x: f64) {
        let t = self.hi + x;
        if self.hi.abs() >= x.abs() {
            self.lo += (self.hi - t) + x;
        } else {
            self.lo += (x - t) + self.hi;
        }
        self.hi = t;
    }
}

#[inline(always)]
fn sum(items: impl Iterator<Item = f64>) -> f64 {
    let mut s = Sum { hi: 0.0, lo: 0.0 };
    for x in items {
        s.add(x);
    }
    if s.lo != 0.0 && s.lo.is_finite() {
        s.hi + s.lo
    } else {
        s.hi
    }
}

/// Python's `x or 1e-300`.
#[inline(always)]
fn nonzero(x: f64) -> f64 {
    if x == 0.0 {
        1e-300
    } else {
        x
    }
}

struct Hmm {
    transition: [Row; K],
    means: Row,
    stds: Row,
    pi: Row,
    gamma: Vec<Row>,
    xi_sum: [Row; K],
    alpha_last: Row,
    emit: Vec<Row>,
    alpha: Vec<Row>,
    beta: Vec<Row>,
    scale: Vec<f64>,
}

impl Hmm {
    /// Means and stds from the quantiles of the series (start of `calibrate`).
    fn init_from_quantiles(&mut self, r: &[f64]) {
        let n = r.len();
        let two = black_box(2.0f64);
        let mut sorted = r.to_vec();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap()); // the caller rejects NaN
        self.means = [sorted[n / 10], sorted[n / 4], sorted[3 * n / 4], sorted[9 * n / 10]];
        for s in 0..K {
            let (low, high) = (self.means[s] - 0.01, self.means[s] + 0.01);
            let local: Vec<f64> = r.iter().copied().filter(|x| low <= *x && *x <= high).collect();
            self.stds[s] = if local.len() > 5 {
                let len = local.len() as f64;
                let mean = sum(local.iter().copied()) / len;
                let var = sum(local.iter().map(|x| (x - mean).powf(two))) / len;
                var.sqrt().max(0.001)
            } else {
                0.01
            };
        }
    }

    /// `_forward_backward`: fills gamma, xi_sum, alpha_last; returns the log-likelihood.
    fn forward_backward(&mut self, r: &[f64]) -> f64 {
        let n = r.len();
        let a = self.transition;
        let root = (2.0 * std::f64::consts::PI).sqrt();

        self.emit.clear();
        for &x in r {
            let mut e = [0.0; K];
            for s in 0..K {
                let sigma = self.stds[s].max(1e-6);
                let z = (x - self.means[s]) / sigma;
                e[s] = ((-0.5 * z * z).exp() / (sigma * root)).max(1e-300);
            }
            self.emit.push(e);
        }

        self.alpha.clear();
        self.scale.clear();
        for t in 0..n {
            let mut v = [0.0; K];
            for j in 0..K {
                let p = if t == 0 {
                    self.pi[j]
                } else {
                    sum((0..K).map(|i| self.alpha[t - 1][i] * a[i][j]))
                };
                v[j] = p * self.emit[t][j];
            }
            let c = nonzero(sum(v.iter().copied()));
            self.alpha.push(v.map(|x| x / c));
            self.scale.push(c);
        }

        self.beta.clear();
        self.beta.resize(n, [1.0; K]);
        for t in (0..n - 1).rev() {
            let (next, e, c) = (self.beta[t + 1], self.emit[t + 1], self.scale[t + 1]);
            for i in 0..K {
                self.beta[t][i] = sum((0..K).map(|j| a[i][j] * e[j] * next[j])) / c;
            }
        }

        self.gamma.clear();
        for t in 0..n {
            let mut g = [0.0; K];
            for i in 0..K {
                g[i] = self.alpha[t][i] * self.beta[t][i];
            }
            let total = nonzero(sum(g.iter().copied()));
            self.gamma.push(g.map(|x| x / total));
        }

        self.xi_sum = [[0.0; K]; K];
        for t in 0..n - 1 {
            let (next, e, c) = (self.beta[t + 1], self.emit[t + 1], self.scale[t + 1]);
            for i in 0..K {
                let ai = self.alpha[t][i];
                for j in 0..K {
                    self.xi_sum[i][j] += ai * a[i][j] * e[j] * next[j] / c;
                }
            }
        }
        self.alpha_last = self.alpha[n - 1];
        sum(self.scale.iter().map(|c| c.ln()))
    }

    /// `_update_params` (M-step).
    fn update_params(&mut self, r: &[f64]) {
        let n = r.len();
        let two = black_box(2.0f64);
        self.pi = self.gamma[0];
        for i in 0..K {
            let denom = sum(self.gamma[..n - 1].iter().map(|g| g[i]));
            if denom > 1e-12 {
                self.transition[i] = self.xi_sum[i].map(|x| x / denom);
                let total = sum(self.transition[i].iter().copied());
                if total > 0.0 {
                    self.transition[i] = self.transition[i].map(|x| x / total);
                }
            }
        }
        for s in 0..K {
            let w = sum(self.gamma.iter().map(|g| g[s]));
            if w > 1e-10 {
                let pairs = || self.gamma.iter().zip(r);
                let mean = sum(pairs().map(|(g, x)| g[s] * x)) / w;
                let var = sum(pairs().map(|(g, x)| g[s] * (x - mean).powf(two))) / w;
                self.means[s] = mean;
                self.stds[s] = var.max(0.0).sqrt().max(0.001);
            }
        }
    }
}

/// `params` (in and out): pi[4], transition[16]. `out`: filtered probs[4], means[4], stds[4],
/// log-likelihood. Returns 0, or 1 if a mean is NaN (nothing written; the caller uses Python).
///
/// # Safety
/// `returns` holds `n` finite values (n >= 50), `params` 20 and `out` 13 values.
#[no_mangle]
pub unsafe extern "C" fn hmm_calibrate(
    returns: *const f64,
    n: usize,
    max_iter: usize,
    params: *mut f64,
    out: *mut f64,
) -> i32 {
    let r = std::slice::from_raw_parts(returns, n);
    let params = std::slice::from_raw_parts_mut(params, K + K * K);
    let out = std::slice::from_raw_parts_mut(out, 3 * K + 1);

    let mut h = Hmm {
        transition: [[0.0; K]; K],
        means: [0.0; K],
        stds: [0.0; K],
        pi: [0.0; K],
        gamma: Vec::with_capacity(n),
        xi_sum: [[0.0; K]; K],
        alpha_last: [0.0; K],
        emit: Vec::with_capacity(n),
        alpha: Vec::with_capacity(n),
        beta: Vec::with_capacity(n),
        scale: Vec::with_capacity(n),
    };
    for i in 0..K {
        h.pi[i] = params[i];
        for j in 0..K {
            h.transition[i][j] = params[K + K * i + j];
        }
    }
    h.init_from_quantiles(r);

    let mut prev = f64::NEG_INFINITY;
    for iteration in 0..max_iter {
        let ll = h.forward_backward(r);
        if iteration > 0 && (ll - prev).abs() < 1e-6 {
            break;
        }
        h.update_params(r);
        prev = ll;
    }
    let ll = h.forward_backward(r);
    if h.means.iter().any(|m| m.is_nan()) {
        return 1;
    }

    // `_sort_states_by_mean`
    let mut order = [0usize, 1, 2, 3];
    order.sort_by(|&x, &y| h.means[x].partial_cmp(&h.means[y]).unwrap());
    for (k, &s) in order.iter().enumerate() {
        out[k] = h.alpha_last[s];
        out[K + k] = h.means[s];
        out[2 * K + k] = h.stds[s];
        params[k] = h.pi[s];
        for (j, &to) in order.iter().enumerate() {
            params[K + K * k + j] = h.transition[s][to];
        }
    }
    out[3 * K] = ll;
    0
}
