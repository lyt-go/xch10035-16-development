<template>
  <section class="page joint-page">
    <header class="page-head">
      <div>
        <h2>联合补查单</h2>
        <p class="page-desc">
          巡查员按同一条路线批量登记测点，把胸径复核与土壤采样分别分派给两组人员；
          改线只搬走点名的那一类作业，另一类与既有结果保持原样。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="tab-review" @click="switchTab('review')">树干测量复核列表</button>
        <button class="btn primary" type="button" data-testid="tab-orders" @click="switchTab('orders')">补查单</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert" data-testid="joint-error">{{ errorMessage }}</p>
    <p v-if="noticeMessage" class="notice-text" role="status" data-testid="joint-notice">{{ noticeMessage }}</p>

    <!-- 分派 -->
    <section v-if="tab === 'orders'" class="joint-block" data-testid="dispatch-panel">
      <h3>按路线分派测点</h3>
      <form class="joint-form" @submit.prevent="submitDispatch">
        <label>
          <span>路线</span>
          <select v-model="dispatchForm.路线" data-testid="dispatch-route">
            <option>北线</option>
            <option>南线</option>
          </select>
        </label>
        <label>
          <span>胸径班组</span>
          <input v-model="dispatchForm.胸径班组" data-testid="dispatch-trunk-team" />
        </label>
        <label>
          <span>土壤班组</span>
          <input v-model="dispatchForm.土壤班组" data-testid="dispatch-soil-team" />
        </label>
        <label>
          <span>巡线人</span>
          <input v-model="dispatchForm.巡线人" data-testid="dispatch-patrol" />
        </label>
        <label>
          <span>测点（逗号分隔）</span>
          <input v-model="dispatchPoints" data-testid="dispatch-points" placeholder="B3,B4,B5" />
        </label>
        <label class="check-item">
          <input v-model="dispatchForm.胸径" type="checkbox" data-testid="dispatch-trunk" />
          <span>分派胸径复核</span>
        </label>
        <label class="check-item">
          <input v-model="dispatchForm.土壤" type="checkbox" data-testid="dispatch-soil" />
          <span>分派土壤采样</span>
        </label>
        <button class="btn primary" type="submit" data-testid="dispatch-submit" :disabled="busy">
          分派联合补查单
        </button>
      </form>
    </section>

    <!-- 补查单列表与明细 -->
    <section v-if="tab === 'orders'" class="joint-block">
      <h3>补查单列表</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>单号</th><th>路线</th><th>状态</th>
              <th>胸径测点</th><th>土壤采样点</th><th>胸径班组</th><th>土壤班组</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="order in orders" :key="order.id" :data-testid="`joint-order-${order.id}`">
              <td>{{ order.单号 }}</td>
              <td>{{ order.路线 }}</td>
              <td>{{ order.status }}</td>
              <td>{{ order.trunk_point_text }}</td>
              <td>{{ order.soil_point_text }}</td>
              <td>{{ order.胸径班组 }}</td>
              <td>{{ order.土壤班组 }}</td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`joint-open-${order.id}`" @click="toggleOrder(order.id)">
                  {{ activeOrderId === order.id ? '收起' : '打开补查单' }}
                </button>
                <button class="link" type="button" :data-testid="`joint-review-${order.id}`" @click="openReview(order.id)">
                  复核
                </button>
              </td>
            </tr>
            <tr v-if="!orders.length">
              <td colspan="8" class="empty-state">还没有联合补查单，先在上方分派。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section v-if="tab === 'orders' && activeOrder" class="joint-block" :data-testid="`joint-detail-${activeOrder.id}`">
      <header class="detail-head">
        <h3>{{ activeOrder.单号 }} · {{ activeOrder.路线 }}</h3>
        <span class="status-tag">{{ activeOrder.status }}</span>
        <button
          v-if="activeOrder.status !== '已验收'"
          class="btn"
          type="button"
          data-testid="joint-accept"
          @click="runOrderAction('验收补查单')"
        >
          验收补查单
        </button>
      </header>

      <div class="joint-columns">
        <article class="joint-column" data-testid="trunk-column">
          <div class="column-head">
            <h4>胸径测点（树干测量）</h4>
            <button
              class="link"
              type="button"
              data-testid="trunk-group-claim"
              @click="act('整组领办', { 作业类型: 'trunk', 班组: activeOrder.胸径班组 })"
            >整组领办</button>
          </div>
          <div
            v-for="point in activeOrder.trunk_points"
            :key="`t-${point.point}`"
            class="point-card"
            :data-testid="`trunk-point-${point.point}`"
          >
            <div class="point-head">
              <strong>{{ point.point }}</strong>
              <span :class="['status-chip', statusClass(point.status)]">{{ point.status }}</span>
            </div>
            <p class="point-meta">
              路线 {{ point.route }} · 分派 {{ point.assigned_team }}
              <template v-if="point.current_handler"> · 当前 {{ point.current_handler }}</template>
            </p>
            <p class="point-meta">胸径：{{ point.胸径CM || '—' }} CM</p>
            <div class="point-actions">
              <button
                v-if="point.status === '待领取' || point.status === '待接续'"
                class="link"
                type="button"
                :data-testid="`trunk-claim-${point.point}`"
                @click="act('领取胸径复核', { 测点: point.point, 班组: point.assigned_team, 路线: point.route, 作业类型: 'trunk' })"
              >领取复核</button>
              <template v-if="point.status === '已接单' || point.status === '已完成'">
                <input
                  v-model="diameterInputs[point.point]"
                  :data-testid="`trunk-diameter-${point.point}`"
                  placeholder="胸径CM"
                  class="inline-input"
                />
                <button
                  class="link"
                  type="button"
                  :data-testid="`trunk-submit-${point.point}`"
                  @click="submitDiameter(point)"
                >提交实测</button>
              </template>
              <button
                v-if="point.status === '已完成'"
                class="link"
                type="button"
                :data-testid="`trunk-adopt-${point.point}`"
                @click="act('采用原胸径', { 测点: point.point, 班组: point.assigned_team })"
              >采用原胸径</button>
              <button
                v-if="point.status === '已完成' && !point.accepted"
                class="link"
                type="button"
                :data-testid="`trunk-accept-${point.point}`"
                @click="act('采用本点胸径', { 测点: point.point, 班组: point.assigned_team })"
              >采用本点</button>
              <button
                v-if="point.status !== '已退回' && point.status !== '已转线' && point.status !== '已采用'"
                class="link danger"
                type="button"
                :data-testid="`trunk-return-${point.point}`"
                @click="act('退回胸径复核', { 测点: point.point, 说明: '误选' })"
              >单独退出</button>
              <button
                v-if="point.status !== '已退回' && point.status !== '已转线' && point.status !== '已完成' && point.status !== '已采用'"
                class="link"
                type="button"
                :data-testid="`trunk-route-${point.point}`"
                @click="submitRouteChange(point, 'trunk')"
              >改走{{ point.route === '北线' ? '南线' : '北线' }}</button>
            </div>
          </div>
          <p v-if="!activeOrder.trunk_points.length" class="empty-state">本单没有分派胸径测点</p>
        </article>

        <article class="joint-column" data-testid="soil-column">
          <div class="column-head">
            <h4>土壤采样点（土壤检测）</h4>
            <button
              class="link"
              type="button"
              data-testid="soil-group-claim"
              @click="act('整组领办', { 作业类型: 'soil', 班组: activeOrder.土壤班组 })"
            >整组领办</button>
          </div>
          <div
            v-for="point in activeOrder.soil_points"
            :key="`s-${point.point}`"
            class="point-card"
            :data-testid="`soil-point-${point.point}`"
          >
            <div class="point-head">
              <strong>{{ point.point }}</strong>
              <span :class="['status-chip', statusClass(point.status)]">{{ point.status }}</span>
            </div>
            <p class="point-meta">
              路线 {{ point.route }} · 分派 {{ point.assigned_team }}
              <template v-if="point.current_handler"> · 当前 {{ point.current_handler }}</template>
            </p>
            <p class="point-meta">补采位置：{{ point.补采位置 || '—' }}</p>
            <p class="point-meta">土样：{{ point.土样编号 || '—' }} · 结果：{{ point.检测结果 || '—' }}</p>
            <div class="point-actions">
              <button
                v-if="point.status === '待领取' || point.status === '待接续'"
                class="link"
                type="button"
                :data-testid="`soil-claim-${point.point}`"
                @click="act('领取土壤采样', { 测点: point.point, 班组: point.assigned_team, 路线: point.route, 作业类型: 'soil' })"
              >{{ point.status === '待接续' ? '接续' : '领取采样' }}</button>
              <template v-if="point.status === '已接单'">
                <input v-model="sampleInputs[point.point].土样编号" :data-testid="`soil-sample-${point.point}`" placeholder="土样编号" class="inline-input" />
                <input v-model="sampleInputs[point.point].检测结果" :data-testid="`soil-result-${point.point}`" placeholder="检测结果" class="inline-input" />
                <input v-model="sampleInputs[point.point].采样点" :data-testid="`soil-position-${point.point}`" placeholder="补采位置" class="inline-input" />
                <button class="link" type="button" :data-testid="`soil-fill-${point.point}`" @click="fillSample(point)">签收回填</button>
              </template>
              <button
                v-if="point.status === '已回填'"
                class="link"
                type="button"
                :data-testid="`soil-upload-${point.point}`"
                @click="act('上传土样', { 测点: point.point, 班组: point.current_handler || point.assigned_team, 作业类型: 'soil' })"
              >上传土样</button>
              <button
                v-if="point.status === '已回填'"
                class="link danger"
                type="button"
                :data-testid="`soil-upload-fail-${point.point}`"
                @click="act('标记上传失败', { 测点: point.point, 说明: '上传失败' })"
              >上传失败</button>
              <button
                v-if="point.status === '已回填'"
                class="link"
                type="button"
                :data-testid="`soil-resample-${point.point}`"
                @click="act('重新采集土样', { 测点: point.point })"
              >重新采集</button>
              <button
                v-if="point.status === '已完成' && !point.accepted"
                class="link"
                type="button"
                :data-testid="`soil-accept-${point.point}`"
                @click="act('采用本点土样', { 测点: point.point, 班组: point.assigned_team })"
              >采用本点</button>
              <button
                v-if="point.status === '上传失败'"
                class="link"
                type="button"
                :data-testid="`soil-retry-${point.point}`"
                @click="act('补传土样', { 测点: point.point, 班组: point.current_handler || point.assigned_team, 作业类型: 'soil' })"
              >单独补传</button>
              <button
                v-if="point.status !== '已退回' && point.status !== '已转线' && point.status !== '已完成'"
                class="link danger"
                type="button"
                :data-testid="`soil-return-${point.point}`"
                @click="act('退回土壤采样', { 测点: point.point, 说明: '误选' })"
              >单独退出</button>
              <button
                v-if="point.status !== '已退回' && point.status !== '已转线' && point.status !== '已完成' && point.status !== '已回填'"
                class="link"
                type="button"
                :data-testid="`soil-route-${point.point}`"
                @click="submitRouteChange(point, 'soil')"
              >改走{{ point.route === '北线' ? '南线' : '北线' }}</button>
            </div>
          </div>
          <p v-if="!activeOrder.soil_points.length" class="empty-state">本单没有分派土壤采样点</p>
        </article>
      </div>

      <div v-if="activeOrder.transfers.length" class="transfer-panel" data-testid="transfer-panel">
        <h4>转线记录</h4>
        <ul>
          <li v-for="(item, index) in activeOrder.transfers" :key="index">
            {{ item.point }} 的{{ item.type_label }}：{{ item.from_route }} → {{ item.to_route }} /
            {{ item.to_team }}（接续单 {{ item.to_order_no }}）
            <button class="link" type="button" :data-testid="`continue-${item.point}`" @click="continueFrom(item)">
              在新单接续
            </button>
          </li>
        </ul>
      </div>
    </section>

    <!-- 树干测量复核列表 -->
    <section v-if="tab === 'review'" class="joint-block" data-testid="review-list">
      <h3>树干测量复核列表</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>单号</th><th>路线</th><th>状态</th><th>复核已完整点位</th><th>全部复核已完整</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in reviewRows" :key="item.id" :data-testid="`review-row-${item.id}`">
              <td>{{ item.单号 }}</td>
              <td>{{ item.路线 }}</td>
              <td>{{ item.status }}</td>
              <td>{{ item.复核已完整点位.join('、') || '—' }}</td>
              <td>{{ item.全部复核已完整 ? '是' : '否' }}</td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`review-open-${item.id}`" @click="openReview(item.id)">
                  打开原补查单
                </button>
              </td>
            </tr>
            <tr v-if="!reviewRows.length">
              <td colspan="6" class="empty-state">还没有可复核的联合补查单。</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="activeReview" class="review-detail" data-testid="review-detail">
        <header class="detail-head">
          <h3>{{ activeReview.单号 }} · {{ activeReview.路线 }}</h3>
          <span class="status-tag">{{ activeReview.status }}</span>
          <span>{{ activeReview.全部复核已完整 ? '本路线复核已完整' : '仍有复核未完整' }}</span>
          <button class="btn" type="button" data-testid="review-open-order" @click="openOrderFromReview">
            打开原补查单
          </button>
        </header>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>点位</th><th>胸径CM</th><th>胸径状态</th><th>胸径班组</th><th>原胸径已采用</th>
                <th>补采位置</th><th>土样编号</th><th>土样状态</th><th>土样是否到达</th>
                <th>土样所在单</th><th>复核已完整</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="point in activeReview.复核明细" :key="point.点位" :data-testid="`review-point-${point.点位}`">
                <td>{{ point.点位 }}</td>
                <td>{{ point.胸径CM || '—' }}</td>
                <td>{{ point.胸径状态 || '—' }}</td>
                <td>{{ point.胸径班组 || '—' }}</td>
                <td>{{ point.胸径已采用 ? '是' : '否' }}{{ point.胸径已验收 ? '（已验收）' : '' }}</td>
                <td>{{ point.补采位置 || '—' }}</td>
                <td>{{ point.土样编号 || '—' }}</td>
                <td>{{ point.土样状态 || '—' }}</td>
                <td>{{ point.土样是否到达 ? '已到达' : '未到达' }}{{ point.土样已验收 ? ' / 已验收' : '' }}</td>
                <td>{{ point.土样所在单 || '—' }}{{ point.土样是否跨线 ? '（跨线）' : '' }}</td>
                <td>{{ point.复核已完整 ? '完整' : point.已退出 ? '已退出' : '未完整' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="point-meta">
          既有结果可查：
          <span v-for="(value, code) in activeReview.既有结果可查" :key="code">
            {{ code }} → 胸径 {{ value.胸径CM || '—' }} / 土样 {{ value.土样状态 || '—' }}；
          </span>
        </p>
        <ul v-if="activeReview.转线记录.length">
          <li v-for="(item, index) in activeReview.转线记录" :key="index">
            {{ item.point }} 的{{ item.type_label }} {{ item.from_route }} → {{ item.to_route }}
            （{{ item.to_team }}，接续单 {{ item.to_order_no }}）
          </li>
        </ul>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  changeJointRoute,
  continueJointPoint,
  dispatchJointOrder,
  listJointOrders,
  loadJointReview,
  loadJointOrder,
  loadJointReviewList,
  runJointAction,
  type JointOrder,
  type JointReview,
  type JointPoint,
} from '@/api/backend-service'

const tab = ref<'orders' | 'review'>('orders')
const orders = ref<JointOrder[]>([])
const reviewRows = ref<JointReview[]>([])
const activeOrderId = ref<number | null>(null)
const detailOrder = ref<JointOrder | null>(null)
const activeReview = ref<JointReview | null>(null)
const errorMessage = ref('')
const noticeMessage = ref('')
const busy = ref(false)
const dispatchPoints = ref('B3,B4,B5')
const dispatchForm = reactive({
  路线: '北线',
  胸径班组: '北线测量组',
  土壤班组: '北线土壤班',
  巡线人: '张巡查',
  胸径: true,
  土壤: true,
})
const diameterInputs = ref<Record<string, string>>({})
const sampleInputs = ref<Record<string, { 土样编号: string; 检测结果: string; 采样点: string }>>({})

const activeOrder = computed(() => detailOrder.value)

function statusClass(status: string) {
  if (status === '已完成' || status === '已采用') return 'done'
  if (status === '已接单' || status === '已回填') return 'active'
  if (status === '已退回' || status === '已转线' || status === '上传失败') return 'warn'
  return 'idle'
}

function reset() {
  errorMessage.value = ''
  noticeMessage.value = ''
}

function seedSampleInputs(order: JointOrder | null) {
  if (!order) return
  for (const point of order.soil_points) {
    const current = sampleInputs.value[point.point]
    sampleInputs.value[point.point] = {
      土样编号: current?.土样编号 ?? String(point.土样编号 ?? ''),
      检测结果: current?.检测结果 ?? String(point.检测结果 ?? ''),
      采样点: current?.采样点 ?? String(point.补采位置 ?? ''),
    }
  }
}

async function reload() {
  try {
    orders.value = await listJointOrders()
    reviewRows.value = await loadJointReviewList()
    if (activeOrderId.value !== null) {
      detailOrder.value = await loadJointOrder(activeOrderId.value)
      seedSampleInputs(detailOrder.value)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '联合补查单读取失败'
  }
}

async function openOrder(orderId: number) {
  activeOrderId.value = orderId
  detailOrder.value = await loadJointOrder(orderId)
  seedSampleInputs(detailOrder.value)
}

async function submitDispatch() {
  reset()
  busy.value = true
  try {
    const points = dispatchPoints.value
      .split(/[,，、\s]+/)
      .map((item) => item.trim())
      .filter(Boolean)
    const pointType = dispatchForm.胸径 && dispatchForm.土壤
      ? '全部'
      : dispatchForm.胸径 ? '胸径' : dispatchForm.土壤 ? '土壤' : ''
    if (!pointType) throw new Error('至少选择胸径复核或土壤采样')
    const result = await dispatchJointOrder({
      路线: dispatchForm.路线,
      胸径班组: dispatchForm.胸径班组,
      土壤班组: dispatchForm.土壤班组,
      巡线人: dispatchForm.巡线人,
      测点: points.map((点位) => ({ 点位, 作业类型: pointType })),
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
    if (result.entry) {
      activeOrderId.value = result.entry.id
      detailOrder.value = await loadJointOrder(result.entry.id)
      seedSampleInputs(detailOrder.value)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '分派失败'
  } finally {
    busy.value = false
  }
}

function toggleOrder(orderId: number) {
  reset()
  if (activeOrderId.value === orderId) {
    activeOrderId.value = null
    detailOrder.value = null
    return
  }
  activeOrderId.value = orderId
  void loadJointOrder(orderId)
    .then((detail) => {
      detailOrder.value = detail
      seedSampleInputs(detail)
    })
    .catch((error: unknown) => {
      errorMessage.value = error instanceof Error ? error.message : '补查单明细读取失败'
    })
}

async function act(action: string, values: Record<string, string>) {
  if (!activeOrder.value) return
  reset()
  try {
    const result = await runJointAction(activeOrder.value.id, action, values)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function runOrderAction(action: string) {
  if (!activeOrder.value) return
  await act(action, {})
}

async function submitDiameter(point: JointPoint) {
  await act('提交胸径实测', {
    测点: point.point,
    班组: point.current_handler || point.assigned_team,
    胸径CM: diameterInputs.value[point.point] ?? '',
    作业类型: 'trunk',
  })
}

async function fillSample(point: JointPoint) {
  const inputs = sampleInputs.value[point.point] ?? { 土样编号: '', 检测结果: '', 采样点: '' }
  await act('签收并回填土样', {
    测点: point.point,
    班组: point.current_handler || point.assigned_team,
    土样编号: inputs.土样编号,
    检测结果: inputs.检测结果,
    采样点: inputs.采样点,
    作业类型: 'soil',
  })
}

async function submitRouteChange(point: JointPoint, type: 'trunk' | 'soil') {
  if (!activeOrder.value) return
  reset()
  try {
    const targetRoute = point.route === '北线' ? '南线' : '北线'
    const team = type === 'trunk'
      ? (targetRoute === '南线' ? '南线测量组' : '北线测量组')
      : (targetRoute === '南线' ? '南线土壤班' : '北线土壤班')
    const result = await changeJointRoute(activeOrder.value.id, {
      测点: point.point,
      作业类型: type,
      路线: targetRoute,
      班组: team,
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '改线失败'
  }
}

async function continueFrom(transfer: Record<string, unknown>) {
  reset()
  try {
    const result = await continueJointPoint(Number(transfer.to_order), {
      测点: String(transfer.point),
      作业类型: String(transfer.type),
      班组: String(transfer.to_team),
      路线: String(transfer.to_route),
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    activeOrderId.value = Number(transfer.to_order)
    await reload()
    detailOrder.value = await loadJointOrder(Number(transfer.to_order))
    seedSampleInputs(detailOrder.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '接续失败'
  }
}

function switchTab(next: 'orders' | 'review') {
  tab.value = next
  reset()
  void reload()
}

async function openOrderFromReview() {
  if (!activeReview.value) return
  tab.value = 'orders'
  await openOrder(activeReview.value.id)
}

async function openReview(orderId: number) {
  reset()
  try {
    activeReview.value = await loadJointReview(orderId)
    tab.value = 'review'
    activeOrderId.value = orderId
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核读取失败'
  }
}

onMounted(async () => {
  if (new URLSearchParams(window.location.search).has('review')) {
    tab.value = 'review'
  }
  await reload()
})
</script>

<style scoped>
.joint-page { --joint-gap: 16px; }
.joint-block { margin: 18px 0; background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
.joint-form { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
.joint-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.joint-form input, .joint-form select, .inline-input { border: 1px solid #9eafa4; border-radius: 6px; padding: 7px 9px; font: inherit; }
.check-item { flex-direction: row !important; align-items: center; gap: 6px !important; }
.joint-columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; margin-top: 14px; }
.joint-column { background: #f7faf7; border: 1px solid var(--border); border-radius: 8px; padding: 12px; }
.column-head { display: flex; justify-content: space-between; align-items: center; }
.point-card { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 10px; margin-bottom: 10px; }
.point-head { display: flex; justify-content: space-between; align-items: center; }
.status-chip { font-size: 11px; padding: 2px 6px; border-radius: 4px; background: #e6ede7; }
.status-chip.done { background: #dcefdc; color: #20642c; }
.status-chip.active { background: #dbeafe; color: #1d4ed8; }
.status-chip.warn { background: #fee2e2; color: #b91c1c; }
.point-meta { font-size: 12px; color: var(--muted); margin: 4px 0; }
.point-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 6px; }
.point-actions .link { min-height: 28px; }
.detail-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.status-tag { background: #dce9cc; color: #163e32; padding: 2px 8px; border-radius: 999px; font-size: 12px; }
.transfer-panel { margin-top: 16px; border-top: 1px solid var(--border); padding-top: 10px; }
.notice-text { color: #166534; }
.error-text { color: #b42318; }
.link.danger { color: #b91c1c; }
</style>
