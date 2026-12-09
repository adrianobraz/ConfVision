function cvSinalEsc(s) {
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
}

function cvSinalGet(url) {
    return $.get(url).then(function (r) { return r || {} }, function () { return {} })
}

function cvSinalDado(arg) {
    if (Array.isArray(arg)) return arg[0] || {}
    return arg || {}
}

function cvSinalItem(resp, cameraId) {
    const lista = (resp && resp.dados) || []
    const id = String(cameraId)
    for (let i = 0; i < lista.length; i++) {
        const item = lista[i] || {}
        if (String(item.camera_id) === id) return item
    }
    return null
}

function cvSinalFalha(resp, cameraId) {
    const lista = (resp && resp.dados) || []
    const id = String(cameraId)
    const marca = 'câmera ' + id
    for (let i = 0; i < lista.length; i++) {
        const item = lista[i] || {}
        const rotulo = String(item.path_label || item.path || '')
        if (String(item.camera_id) === id || rotulo.indexOf(marca) >= 0) return item
    }
    return null
}

function cvSinalBanido(resp, cameraId, ip) {
    const lista = (resp && resp.dados) || []
    const id = String(cameraId)
    for (let i = 0; i < lista.length; i++) {
        const item = lista[i] || {}
        if (ip && item.ip && item.ip === ip) return item
        if (String(item.camera_id || '') === id) return item
    }
    return null
}

function cvSinalBarras(n) {
    let html = '<span class="cv-sinal-bars" aria-hidden="true">'
    for (let i = 1; i <= 4; i++) {
        html += '<i class="' + (i <= n ? 'on' : '') + '"></i>'
    }
    return html + '</span>'
}

function cvSinalClassificar(a, b, segundos, falha, ban) {
    const agora = new Date()
    const base = { atualizado: agora.toLocaleTimeString('pt-BR'), kbps: null, barras: 0, situacao: '', diagnostico: '' }
    if (ban) {
        return Object.assign(base, {
            situacao: 'IP banido',
            diagnostico: 'O IP ' + (ban.ip || '') + ' está bloqueado no RTMP Guard. Desbloqueie o IP ou aguarde o fim do ban antes de publicar de novo.'
        })
    }
    const publicado = a || b
    const bytesA = a && a.bytes_recebidos != null ? Number(a.bytes_recebidos) : null
    const bytesB = b && b.bytes_recebidos != null ? Number(b.bytes_recebidos) : null
    if (!publicado) {
        if (falha && falha.titulo) {
            return Object.assign(base, {
                situacao: falha.titulo,
                diagnostico: falha.dica || 'A câmera não está publicando no MediaMTX.'
            })
        }
        return Object.assign(base, {
            situacao: 'Sem publicação RTMP',
            diagnostico: 'Nenhum path desta câmera está ativo no MediaMTX. Confira a URL RTMP, a chave e se o equipamento está enviando.'
        })
    }
    if (bytesA == null || bytesB == null || !(segundos > 0)) {
        return Object.assign(base, {
            barras: 0,
            situacao: 'Publicada, sem contador de bytes',
            diagnostico: 'A câmera aparece no MediaMTX, mas a resposta do guard não traz bytes recebidos. O kbps não é estimado a partir de online/offline.'
        })
    }
    const delta = bytesB - bytesA
    if (delta < 0) {
        return Object.assign(base, {
            situacao: 'Contador reiniciou',
            diagnostico: 'O contador de bytes voltou. A próxima leitura, em alguns segundos, mostra o ritmo.'
        })
    }
    const kbps = Math.round((delta * 8) / segundos / 1000)
    const tracks = Array.isArray((b || a).tracks) ? (b || a).tracks : null
    let barras = 4
    let situacao = 'Transmissão estável'
    let diagnostico = 'Os bytes recebidos no path estão em ritmo contínuo.'
    if (kbps < 8) {
        barras = 1
        situacao = 'Publicação com bitrate próximo de zero'
        diagnostico = 'O path está publicado, mas quase nenhum byte chegou neste intervalo. Verifique encode, codec H.264 e se a câmera realmente está enviando vídeo.'
    } else if (kbps < 150) {
        barras = 2
        situacao = 'Bitrate baixo'
        diagnostico = 'Chegam poucos dados. A imagem pode ficar travada ou em baixa qualidade. Aumente o bitrate da câmera ou confira a rede do cliente.'
    } else if (kbps < 600) {
        barras = 3
        situacao = 'Sinal regular'
        diagnostico = 'A transmissão está chegando. Se a imagem oscilar, revise o bitrate e a estabilidade da rede do cliente.'
    }
    if (tracks && tracks.length === 0 && kbps < 150) {
        diagnostico += ' O path não anunciou frame de vídeo.'
    }
    return Object.assign(base, { kbps: kbps, barras: barras, situacao: situacao, diagnostico: diagnostico })
}

function cvSinalHtml(estado) {
    const kbps = estado.kbps == null ? '—' : (estado.kbps + ' kbps')
    return '<div class="cv-sinal">' +
        cvSinalBarras(estado.barras || 0) +
        '<div class="cv-sinal-texto">' +
        '<strong>' + cvSinalEsc(estado.situacao) + '</strong>' +
        '<span>' + cvSinalEsc(kbps) + ' · atualizado ' + cvSinalEsc(estado.atualizado || '') + '</span>' +
        '<p>' + cvSinalEsc(estado.diagnostico) + '</p>' +
        '</div></div>'
}

function cvSinalMedir(el) {
    if (!el || el._cvBusy || !el._cvCam) return
    el._cvBusy = true
    const cam = el._cvCam
    $.when(cvSinalGet('/api/rtmp-online'), cvSinalGet('/api/rtmp-falhas'), cvSinalGet('/api/rtmp-bans/franqueado'))
        .done(function (online, falhas, bans) {
            const inicio = Date.now()
            const a = cvSinalItem(cvSinalDado(online), cam)
            window.setTimeout(function () {
                if (el._cvCam !== cam) {
                    el._cvBusy = false
                    return
                }
                cvSinalGet('/api/rtmp-online').done(function (online2) {
                    const segundos = (Date.now() - inicio) / 1000
                    const b = cvSinalItem(online2, cam)
                    const ip = (b && b.ip) || (a && a.ip) || ''
                    const estado = cvSinalClassificar(
                        a,
                        b,
                        segundos,
                        cvSinalFalha(cvSinalDado(falhas), cam),
                        cvSinalBanido(cvSinalDado(bans), cam, ip && ip !== '—' ? ip : '')
                    )
                    el.innerHTML = cvSinalHtml(estado)
                    el._cvBusy = false
                }).fail(function () {
                    el._cvBusy = false
                })
            }, 2000)
        })
        .fail(function () { el._cvBusy = false })
}

function cvSinalObservar(selector, cameraId) {
    const el = typeof selector === 'string' ? document.querySelector(selector) : selector
    if (!el) return
    if (el._cvTimer) window.clearInterval(el._cvTimer)
    el._cvCam = String(cameraId || '')
    el._cvBusy = false
    if (!el._cvCam) {
        el.innerHTML = ''
        return
    }
    cvSinalMedir(el)
    el._cvTimer = window.setInterval(function () { cvSinalMedir(el) }, 8000)
}

window.cvSinalClassificar = cvSinalClassificar
window.cvSinalObservar = cvSinalObservar
