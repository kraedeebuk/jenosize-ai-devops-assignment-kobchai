{{- define "jenie.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "jenie.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "jenie.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
app.kubernetes.io/name: {{ include "jenie.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
environment: {{ .Values.environment | quote }}
{{- end -}}

{{/* usage: include "jenie.selectorLabels" (dict "root" . "component" "api") */}}
{{- define "jenie.selectorLabels" -}}
app.kubernetes.io/name: {{ include "jenie.name" .root }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "jenie.imageTag" -}}
{{- required "image.tag is required: pass an immutable tag, e.g. --set image.tag=$(git rev-parse --short HEAD)" .Values.image.tag -}}
{{- end -}}

{{- define "jenie.apiImage" -}}
{{- printf "%s:%s" .Values.image.apiRepository (include "jenie.imageTag" .) -}}
{{- end -}}

{{- define "jenie.workerImage" -}}
{{- printf "%s:%s" .Values.image.workerRepository (include "jenie.imageTag" .) -}}
{{- end -}}

{{- define "jenie.serviceAccountName" -}}
{{- include "jenie.fullname" . -}}
{{- end -}}

{{/* DATABASE_URL for app pods. The password comes from the Secret and is expanded by Kubernetes
     ($(VAR) works because POSTGRES_PASSWORD is defined first in the same env list). */}}
{{- define "jenie.dbEnv" -}}
{{- if .Values.postgres.enabled }}
- name: POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secrets.existingSecret }}
      key: {{ .Values.secrets.passwordKey }}
- name: DATABASE_URL
  value: "postgresql://{{ .Values.postgres.user }}:$(POSTGRES_PASSWORD)@{{ include "jenie.fullname" . }}-postgres:5432/{{ .Values.postgres.database }}"
{{- else }}
- name: DATABASE_URL
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secrets.existingSecret }}
      key: {{ .Values.secrets.externalDatabaseUrlKey }}
{{- end }}
{{- end -}}

{{- define "jenie.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
runAsNonRoot: true
capabilities:
  drop: ["ALL"]
{{- end -}}

{{/* Egress shared by API and indexer pods: DNS + PostgreSQL only. */}}
{{- define "jenie.egressDatabaseAndDns" -}}
- to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
  ports:
    - {port: 53, protocol: UDP}
    - {port: 53, protocol: TCP}
{{- if .Values.postgres.enabled }}
- to:
    - podSelector:
        matchLabels:
          {{- include "jenie.selectorLabels" (dict "root" . "component" "postgres") | nindent 10 }}
  ports:
    - port: 5432
{{- else }}
- to:
    - ipBlock:
        cidr: {{ required "networkPolicy.externalDatabaseCidr is required when postgres.enabled=false" .Values.networkPolicy.externalDatabaseCidr | quote }}
  ports:
    - port: 5432
{{- end }}
{{- end -}}
