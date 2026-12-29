from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    host = DeclareLaunchArgument('host', default_value='127.0.0.1',
                                description='HTTP 服务监听地址，0.0.0.0 可供局域网访问')
    port = DeclareLaunchArgument('port', default_value='8080',
                                description='HTTP 服务端口')

    return LaunchDescription([
        host,
        port,
        Node(
            package='air_ground_tower',
            executable='fleet_sim',
            name='fleet_sim',
            output='screen',
        ),
        Node(
            package='air_ground_tower',
            executable='tower_server',
            name='tower_server',
            output='screen',
            parameters=[{
                'host': LaunchConfiguration('host'),
                'port': LaunchConfiguration('port'),
            }],
        ),
    ])
