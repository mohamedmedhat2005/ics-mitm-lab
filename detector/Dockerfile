# Live cross-channel + XGBoost detector node for the full-stack experiment.
#
# Runs INSIDE the PLC network namespace (launched with `docker run --network
# container:<plc>`), so its off-path read of 127.0.0.1:502 is delivered over the
# loopback device and accepted by the "502 loopback-only" lock -- no sudo/nsenter,
# no weakening of the lock (the detector is netns-internal, not a whitelisted peer).
#
# Library versions are pinned to the frozen detector settings used in the phase29
# campaigns so the deployed XGBoost model and its 5%-FP threshold are reproducible
# (same versions as the scratchpad xgbvenv: xgboost 3.5.0 / scikit-learn 1.10.0 /
# numpy 2.4.6 / pandas 2.3.3 / scipy 1.17.1 / psutil 7.1.0 on python 3.14).
FROM python:3.14-slim
RUN pip install --no-cache-dir \
    numpy==2.4.6 \
    pandas==2.3.3 \
    scipy==1.17.1 \
    scikit-learn==1.10.0 \
    xgboost==3.5.0 \
    psutil==7.1.0 \
    pymodbus==3.7.0
ENV PYTHONPATH=/app
WORKDIR /app
CMD ["sleep", "infinity"]
