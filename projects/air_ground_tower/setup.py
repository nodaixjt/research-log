from setuptools import find_packages, setup

package_name = 'air_ground_tower'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml', 'air_ground_tower/dashboard.html']),
        ('share/' + package_name + '/launch', ['launch/tower_demo.launch.py']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='x',
    maintainer_email='x@example.com',
    description='空地协同集群塔台：二维 GUI + 任务下发 + A* 路径规划 + 失联改派',
    license='MIT',
    entry_points={
        'console_scripts': [
            'fleet_sim = air_ground_tower.fleet_sim:main',
            'tower_server = air_ground_tower.tower_server:main',
        ],
    },
)
