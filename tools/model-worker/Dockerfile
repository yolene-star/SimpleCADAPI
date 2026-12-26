FROM public.ecr.aws/docker/library/python:3.12-slim
COPY dependencies/ /usr/local/lib/python3.12/site-packages/
COPY sdk/ /usr/local/lib/python3.12/site-packages/simplecadapi/
RUN python -I -c "import simplecadapi as s; assert s.make_box_rsolid(1,1,1).get_volume() > 0"
ENV HOME=/tmp SCA_JOBS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python", "-I", "-B", "-m", "simplecadapi.editor.model_worker"]
