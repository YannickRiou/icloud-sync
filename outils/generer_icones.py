"""Génère les images de l'interface dans icloud_albums/ (icône, chevrons du sélecteur d'heure, écran de démarrage).

Usage : python outils/generer_icones.py
Dessin par code avec QPainter : aucune dépendance au-delà de PySide6.
"""

import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # le rendu hors écran ne voit pas les polices système

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
)

DOSSIER = Path(__file__).resolve().parent.parent / "icloud_albums"
BLEU_CLAIR = QColor("#5AA9FF")
BLEU_FONCE = QColor("#0A5BE0")
GRIS = QColor("#5F5F64")
TAILLES_ICO = (16, 24, 32, 48, 64, 128, 256)


def nouvelle_image(taille: int) -> tuple[QImage, QPainter]:
    image = QImage(taille, taille, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    peintre = QPainter(image)
    peintre.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    return image, peintre


def carte(peintre: QPainter, centre: QPointF, cote: float, angle: float, couleur: QColor):
    """Une « photo » : carré arrondi pivoté autour de son centre."""
    peintre.save()
    peintre.translate(centre)
    peintre.rotate(angle)
    peintre.setPen(Qt.NoPen)
    peintre.setBrush(couleur)
    peintre.drawRoundedRect(QRectF(-cote / 2, -cote / 2, cote, cote), cote * 0.14, cote * 0.14)
    peintre.restore()


def icone(taille: int) -> QImage:
    """Carré arrondi à dégradé bleu, trois photos blanches empilées ; celle de devant montre un soleil et des collines."""
    image, p = nouvelle_image(taille)
    t = float(taille)
    fond = QLinearGradient(0, 0, t * 0.35, t)
    fond.setColorAt(0, BLEU_CLAIR)
    fond.setColorAt(1, BLEU_FONCE)
    p.setPen(Qt.NoPen)
    p.setBrush(fond)
    p.drawRoundedRect(QRectF(0, 0, t, t), t * 0.225, t * 0.225)

    centre = QPointF(t * 0.5, t * 0.52)
    cote = t * 0.50
    if taille >= 24:
        carte(p, centre + QPointF(-t * 0.02, -t * 0.03), cote, -14, QColor(255, 255, 255, 110))
        carte(p, centre + QPointF(t * 0.01, -t * 0.015), cote, 8, QColor(255, 255, 255, 190))
    else:
        carte(p, centre + QPointF(0, -t * 0.03), cote, -10, QColor(255, 255, 255, 170))
    carte(p, centre + QPointF(0, t * 0.02), cote, 0, QColor("#FFFFFF"))

    if taille >= 24:  # la barre des tâches affiche du 24 ou du 32 px
        # Contenu de la photo de devant, clippé dans son rectangle arrondi.
        haut_gauche = QPointF(centre.x() - cote / 2, centre.y() + t * 0.02 - cote / 2)
        zone = QPainterPath()
        zone.addRoundedRect(QRectF(haut_gauche, QPointF(haut_gauche.x() + cote, haut_gauche.y() + cote)),
                            cote * 0.14, cote * 0.14)
        p.setClipPath(zone)
        x0, y0 = haut_gauche.x(), haut_gauche.y()
        p.setBrush(BLEU_FONCE)
        p.drawEllipse(QPointF(x0 + cote * 0.68, y0 + cote * 0.32), cote * 0.10, cote * 0.10)
        collines = QPainterPath(QPointF(x0, y0 + cote))
        collines.lineTo(x0, y0 + cote * 0.78)
        collines.lineTo(x0 + cote * 0.32, y0 + cote * 0.52)
        collines.lineTo(x0 + cote * 0.58, y0 + cote * 0.74)
        collines.lineTo(x0 + cote * 0.74, y0 + cote * 0.62)
        collines.lineTo(x0 + cote, y0 + cote * 0.8)
        collines.lineTo(x0 + cote, y0 + cote)
        collines.closeSubpath()
        p.setBrush(QColor("#9CC8FF"))
        p.drawPath(collines)
    p.end()
    return image


def picto_trace(taille: int, points: list[tuple[float, float]], couleur: QColor, epaisseur: float) -> QImage:
    """Trait en polyligne aux bouts arrondis (coche, chevrons). Coordonnées en fraction de la taille."""
    image, p = nouvelle_image(taille)
    p.setPen(QPen(couleur, epaisseur * taille, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    chemin = QPainterPath(QPointF(points[0][0] * taille, points[0][1] * taille))
    for x, y in points[1:]:
        chemin.lineTo(x * taille, y * taille)
    p.drawPath(chemin)
    p.end()
    return image


def octets_png(image: QImage) -> bytes:
    tampon = QByteArray()
    flux = QBuffer(tampon)
    flux.open(QIODevice.WriteOnly)
    image.save(flux, "PNG")
    return bytes(tampon)


def ecrire_ico(chemin: Path, tailles: tuple[int, ...]) -> None:
    """ICO multi-tailles dont chaque entrée est un PNG dessiné à sa taille (net en 16 px)."""
    pngs = [octets_png(icone(t)) for t in tailles]
    entete = struct.pack("<HHH", 0, 1, len(tailles))
    decalage = 6 + 16 * len(tailles)
    entrees = b""
    for t, png in zip(tailles, pngs):
        entrees += struct.pack("<BBBBHHII", t % 256, t % 256, 0, 0, 1, 32, len(png), decalage)
        decalage += len(png)
    chemin.write_bytes(entete + entrees + b"".join(pngs))


def ecran_demarrage() -> QImage:
    """Image affichée pendant que l'exécutable se décompresse : logo, nom, indicateur de chargement."""
    largeur, hauteur = 420, 260
    image = QImage(largeur, hauteur, QImage.Format_RGB32)  # opaque : la fenêtre de démarrage n'a pas de transparence
    image.fill(QColor("#EEF3FF"))
    p = QPainter(image)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.setPen(Qt.NoPen)
    # Mêmes taches de couleur floues que le fond de la fenêtre principale.
    for x, y, rayon, couleur in ((0.05, 0.0, 300, "#BBD9FF"), (1.0, 0.25, 280, "#D9CCFF"), (0.35, 1.1, 260, "#FFD9E6")):
        tache = QRadialGradient(QPointF(largeur * x, hauteur * y), rayon)
        tache.setColorAt(0, QColor(couleur))
        tache.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(tache)
        p.drawRect(0, 0, largeur, hauteur)
    p.drawImage(QPointF((largeur - 88) / 2, 44), icone(88))
    p.setPen(QColor("#1C1C1E"))
    p.setFont(QFont("Segoe UI", 17, QFont.DemiBold))
    p.drawText(QRectF(0, 142, largeur, 36), Qt.AlignCenter, "Albums iCloud")
    # Indicateur de chargement : anneau gris et arc bleu. Image fixe, l'écran de démarrage ne sait pas animer.
    anneau = QRectF(largeur / 2 - 13, 196, 26, 26)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(28, 28, 30, 36), 3.5))
    p.drawEllipse(anneau)
    p.setPen(QPen(QColor("#007AFF"), 3.5, Qt.SolidLine, Qt.RoundCap))
    p.drawArc(anneau, 90 * 16, -100 * 16)  # angles en seizièmes de degré, depuis le haut
    p.end()
    return image


def main() -> None:
    _app = QGuiApplication([])
    ecrire_ico(DOSSIER / "icone.ico", TAILLES_ICO)
    icone(256).save(str(DOSSIER / "icone.png"))
    ecran_demarrage().save(str(DOSSIER / "demarrage.png"))
    # Chevrons du QSS, en 1x et @2x (Qt choisit selon l'échelle d'affichage).
    for suffixe, facteur in (("", 1), ("@2x", 2)):
        haut = picto_trace(10 * facteur, [(0.2, 0.65), (0.5, 0.35), (0.8, 0.65)], GRIS, 0.16)
        haut.save(str(DOSSIER / f"chevron_haut{suffixe}.png"))
        bas = picto_trace(10 * facteur, [(0.2, 0.35), (0.5, 0.65), (0.8, 0.35)], GRIS, 0.16)
        bas.save(str(DOSSIER / f"chevron_bas{suffixe}.png"))


if __name__ == "__main__":
    main()
