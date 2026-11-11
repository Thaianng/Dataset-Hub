// Build the Dataset Hub images and push them to Harbor with the short commit sha as tag.
// ArgoCD Image Updater (gitops-config/image-updater/dataset-hub-h200.yaml) bumps the
// tags in gitops-config; ArgoCD then deploys helm-charts/dataset-hub to the h200 cluster.
pipeline {
  agent none
  environment {
    REGISTRY      = "harbor-core.harbor.svc.cluster.local:80"
    PROJECT       = "mlops"
    IMAGE_PREFIX  = "dataset-hub"
    GITEA_URL     = "http://gitea-http.gitea.svc.cluster.local:3000"
    GITEA_REPO    = "vts-ai/Dataset_Hub"
  }

  stages {
    stage('Build & Push Images (Kaniko)') {
      agent {
        kubernetes {
          // One Kaniko container per image: Kaniko wipes its container filesystem after a
          // build, so a container cannot run a second build. The four builds run in parallel.
          yaml """
apiVersion: v1
kind: Pod
spec:
  containers:
  - name: kaniko-server
    image: gcr.io/kaniko-project/executor:debug
    command:
    - /busybox/cat
    tty: true
    resources:
      requests:
        cpu: "1"
        memory: 2Gi
      limits:
        memory: 6Gi
    volumeMounts:
    - name: workspace-volume
      mountPath: /home/jenkins/agent
  - name: kaniko-ui
    image: gcr.io/kaniko-project/executor:debug
    command:
    - /busybox/cat
    tty: true
    resources:
      requests:
        cpu: "2"
        memory: 6Gi
      limits:
        memory: 12Gi
    volumeMounts:
    - name: workspace-volume
      mountPath: /home/jenkins/agent
  - name: kaniko-grafana
    image: gcr.io/kaniko-project/executor:debug
    command:
    - /busybox/cat
    tty: true
    resources:
      requests:
        cpu: "250m"
        memory: 512Mi
      limits:
        memory: 2Gi
    volumeMounts:
    - name: workspace-volume
      mountPath: /home/jenkins/agent
  - name: kaniko-vector
    image: gcr.io/kaniko-project/executor:debug
    command:
    - /busybox/cat
    tty: true
    resources:
      requests:
        cpu: "250m"
        memory: 512Mi
      limits:
        memory: 2Gi
    volumeMounts:
    - name: workspace-volume
      mountPath: /home/jenkins/agent
  volumes:
  - name: workspace-volume
    emptyDir: {}
"""
        }
      }

      steps {
        checkout scm
        script {
          env.TAG = sh(
            script: "git rev-parse --short HEAD",
            returnStdout: true
          ).trim()
          env.GIT_COMMIT_FULL = sh(
            script: "git rev-parse HEAD",
            returnStdout: true
          ).trim()
          echo "Building tag: ${env.TAG} | commit: ${env.GIT_COMMIT_FULL}"
        }

        // Notify pending — runs on jnlp container (curl available)
        withCredentials([string(credentialsId: 'gitea-token', variable: 'GITEA_TOKEN')]) {
          sh """
            curl -s -o /dev/null -X POST \
              "${GITEA_URL}/api/v1/repos/${GITEA_REPO}/statuses/${GIT_COMMIT_FULL}" \
              -H "Authorization: token \${GITEA_TOKEN}" \
              -H "Content-Type: application/json" \
              -d '{"state":"pending","context":"jenkins/build","description":"Building...","target_url":"'"${BUILD_URL}"'"}'
          """
        }

        script {
          // [image suffix, Kaniko context (relative to repo root), Dockerfile]
          // Contexts match cvat/hub-infra/compose.yml so local and CI builds stay identical.
          def images = [
            ['server',  '.',    'cvat/hub-infra/Dockerfile.server'],
            ['ui',      'cvat', 'cvat/Dockerfile.ui'],
            ['grafana', '.',    'cvat/hub-infra/Dockerfile.grafana'],
            ['vector',  '.',    'cvat/hub-infra/Dockerfile.vector'],
          ]
          def builds = [:]
          for (image in images) {
            def spec = image
            builds[spec[0]] = { kanikoBuild(spec[0], spec[1], spec[2]) }
          }
          parallel builds
        }

        // Notify success — still inside the agent pod, no need to wait for a new executor
        withCredentials([string(credentialsId: 'gitea-token', variable: 'GITEA_TOKEN')]) {
          sh """
            curl -s -o /dev/null -X POST \
              "${GITEA_URL}/api/v1/repos/${GITEA_REPO}/statuses/${GIT_COMMIT_FULL}" \
              -H "Authorization: token \${GITEA_TOKEN}" \
              -H "Content-Type: application/json" \
              -d '{"state":"success","context":"jenkins/build","description":"Build and push succeeded ✅","target_url":"'"${BUILD_URL}"'"}'
          """
        }

        echo "✅ Images pushed: ${env.REGISTRY}/${env.PROJECT}/${env.IMAGE_PREFIX}-{server,ui,grafana,vector}:${env.TAG}"
      }

      // Runs inside the build pod: the built-in node has no executors.
      post {
        failure {
          script {
            if (env.GIT_COMMIT_FULL) {
              withCredentials([string(credentialsId: 'gitea-token', variable: 'GITEA_TOKEN')]) {
                sh """
                  curl -s -o /dev/null -X POST \
                    "${GITEA_URL}/api/v1/repos/${GITEA_REPO}/statuses/${GIT_COMMIT_FULL}" \
                    -H "Authorization: token \${GITEA_TOKEN}" \
                    -H "Content-Type: application/json" \
                    -d '{"state":"failure","context":"jenkins/build","description":"Build failed ❌","target_url":"'"${BUILD_URL}"'"}'
                """
              }
            }
          }
        }
      }
    }
  }
}

// Build one image in its own Kaniko container (container name: kaniko-<suffix>).
def kanikoBuild(String suffix, String context, String dockerfile) {
  container("kaniko-${suffix}") {
    withCredentials([usernamePassword(
      credentialsId: '550c638f-b875-4939-9f62-11f4b804c80f',
      usernameVariable: 'USERNAME',
      passwordVariable: 'PASSWORD'
    )]) {
      def registry    = env.REGISTRY
      def destination = "${env.REGISTRY}/${env.PROJECT}/${env.IMAGE_PREFIX}-${suffix}:${env.TAG}"
      sh """
        mkdir -p /kaniko/.docker
        AUTH=\$(echo -n "\${USERNAME}:\${PASSWORD}" | base64 | tr -d '\\n')
        printf '{\\n  "auths": {\\n    "${registry}": {\\n      "auth": "%s"\\n    }\\n  }\\n}' "\$AUTH" > /kaniko/.docker/config.json
        /kaniko/executor \\
          --dockerfile=${env.WORKSPACE}/${dockerfile} \\
          --context=${env.WORKSPACE}/${context} \\
          --destination=${destination} \\
          --compressed-caching=false \\
          --insecure \\
          --insecure-registry ${registry} \\
          --skip-tls-verify \\
          --skip-tls-verify-pull
      """
    }
  }
}
