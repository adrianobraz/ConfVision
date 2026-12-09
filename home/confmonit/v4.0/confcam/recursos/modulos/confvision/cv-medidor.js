function cvMedidorNum(v) {
    if (v == null || v === '') return null
    const n = Number(v)
    return Number.isFinite(n) ? n : null
}

function cvMedidorEsc(s) {
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
}

function cvMedidorTexto(estado, sobra) {
    if (estado === 'indisponivel') return 'O consumo real ainda não pôde ser lido. A sobra não é calculada.'
    if (estado === 'sem_liberacao') return 'Não há cota liberada para esta medição.'
    if (estado === 'limite' || (sobra != null && sobra <= 0)) {
        return 'Não há capacidade disponível para novas gravações.'
    }
    if (estado === 'atencao') return 'A ocupação passou de 80% da capacidade liberada.'
    return 'Há espaço livre dentro da capacidade liberada.'
}

function cvMedidorRender(el, data) {
    if (!el) return
    data = data || {}
    const liberado = cvMedidorNum(data.liberado_mb)
    const salvo = cvMedidorNum(data.salvo_mb)
    const sobra = cvMedidorNum(data.sobra_mb)
    const pct = cvMedidorNum(data.ocupacao_pct)
    const estado = data.estado || (salvo == null ? 'indisponivel' : 'normal')
    const anel = pct == null ? 0 : Math.max(0, Math.min(100, pct))
    const circ = 289
    const dash = Math.round(circ * (1 - anel / 100))
    const pctTxt = pct == null ? '—' : (pct + '%')
    const fmt = function (n) { return n == null ? '—' : (n + ' MB') }
    const banco = cvMedidorNum(data.uso_mb_banco)
    let extra = ''
    if (data.fonte_salvo === 's3' && banco != null && banco !== salvo) {
        extra += '<p class="cv-medidor-extra">Registro no banco: ' + banco + ' MB. Esse valor não entra em Salvo.</p>'
    }
    if (data.erro_s3) {
        extra += '<p class="cv-medidor-extra">Leitura S3: ' + cvMedidorEsc(data.erro_s3) + '</p>'
    }
    const alocado = cvMedidorNum(data.alocado_mb)
    if (alocado != null) {
        extra += '<p class="cv-medidor-extra">Alocado nas cotas das câmeras: ' + alocado + ' MB. Livre para novas cotas: ' +
            fmt(cvMedidorNum(data.livre_alocacao_mb)) + '.</p>'
    }
    if (data.nota) extra += '<p class="cv-medidor-extra">' + cvMedidorEsc(data.nota) + '</p>'
    el.innerHTML =
        '<section class="cv-medidor" data-estado="' + cvMedidorEsc(estado) + '">' +
        '<header class="cv-medidor-head"><strong>' + cvMedidorEsc(data.titulo || 'Armazenamento') + '</strong>' +
        '<span>' + pctTxt + ' ocupado</span></header>' +
        '<div class="cv-medidor-ring">' +
        '<svg viewBox="0 0 120 120" aria-hidden="true">' +
        '<circle class="cv-medidor-trilha" cx="60" cy="60" r="46"></circle>' +
        '<circle class="cv-medidor-valor" cx="60" cy="60" r="46" stroke-dasharray="' + circ + '" stroke-dashoffset="' + dash + '"></circle>' +
        '</svg>' +
        '<div class="cv-medidor-pct"><strong>' + pctTxt + '</strong><span>ocupado</span></div>' +
        '</div>' +
        '<div class="cv-medidor-barra" aria-hidden="true"><span style="width:' + anel + '%"></span></div>' +
        '<ul class="cv-medidor-nums">' +
        '<li><span>Salvo</span><strong>' + fmt(salvo) + '</strong></li>' +
        '<li><span>Liberado</span><strong>' + fmt(liberado) + '</strong></li>' +
        '<li><span>Sobra</span><strong>' + fmt(sobra) + '</strong></li>' +
        '</ul>' +
        '<p class="cv-medidor-msg">' + cvMedidorTexto(estado, sobra) + '</p>' +
        extra +
        '</section>'
}

window.cvMedidorRender = cvMedidorRender
